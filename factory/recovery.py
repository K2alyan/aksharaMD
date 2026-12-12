"""Reconcile durable publication state using read-only GitHub operations."""

import re

from .adapters import GitHub, Repository
from .policy import SECRET, Blocked, require
from .state import Ledger


def release_unpublished(ledger: Ledger, github: GitHub, repo: Repository, issue: int) -> None:
    """Reconcile a stopped publication under the operator's coordinator lock."""
    row = next((task for task in ledger.list() if task["issue"] == issue), None)
    if row is None or not (
        row["status"] == "interrupted" and row["head"] and row["pr_open"] and row["pr_number"] is None
    ):
        raise Blocked("Issue has no unresolved publication reservation")
    branch = row["branch"]
    require(github.existing(branch) is None, "An existing PR still reserves this task scope")
    require(repo.remote_task_head(branch) is None, "A remote task branch still reserves this task scope")
    require(github.existing(branch) is None, "A PR appeared during reconciliation")
    ledger.release_unpublished(issue, row["head"])


def poll_publications(ledger: Ledger, github: GitHub, issue: int | None = None) -> int:
    failures = 0
    for row in ledger.list():
        if issue is not None and row["issue"] != issue:
            continue
        try:
            _poll_task(ledger, github, row)
        except (Blocked, KeyError, TypeError, OSError, ValueError) as exc:
            failures += 1
            reason = str(exc) if isinstance(exc, Blocked) else f"Unexpected {type(exc).__name__}"
            ledger.event(row["issue"], "ci_poll_failure", {"failure": reason})
            if row["status"] == "ci_pending":
                ledger.record_ci(row["issue"], "unavailable", {})
    return failures


def _poll_task(ledger: Ledger, github: GitHub, row: dict) -> None:
    issue = row["issue"]
    if row["status"] == "interrupted" and row["head"] and row["pr_open"]:
        pr = github.existing(row["branch"])
        if pr is not None:
            github.validate_pr(pr, row["branch"], row["head"])
            require(
                pr.get("draft") is True and pr.get("state") == "open",
                "Recovered PR requires manual inspection",
            )
            ledger.transition(
                issue,
                "ci_pending",
                pr_url=pr["html_url"],
                pr_number=pr["number"],
                ci_status="pending",
                failure=None,
            )
        return
    if not row["pr_number"] or (not row["pr_open"] and row["status"] != "ci_pending"):
        return
    pr = github.pull_request(row["pr_number"])
    if row["status"] != "ci_pending":
        if pr["state"] == "closed":
            ledger.close_pr(issue)
        return
    try:
        github.validate_pr(pr, row["branch"], row["head"])
    except Blocked as exc:
        ledger.transition(issue, "ci_failed", ci_status="changed", failure=str(exc))
        return
    if pr["state"] == "closed" and not pr.get("merged"):
        ledger.close_pr(issue)
        ledger.transition(issue, "ci_failed", ci_status="closed")
        return
    status, checks = github.checks(row["head"])
    safe_checks = {
        name: value
        for name, value in checks.items()
        if re.fullmatch(r"[\w ()./-]{1,100}", name) and not SECRET.search(name)
    }
    if pr["state"] == "closed" and status != "pending":
        ledger.close_pr(issue)
    ledger.record_ci(issue, status, safe_checks)
