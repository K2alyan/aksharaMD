"""Read-only backlog ranking and next-dispatch preview."""

import json
from collections.abc import Iterator

from .adapters import GitHub
from .policy import Blocked, Config, eligible, issue_snapshot
from .state import RUNNING, Ledger


def plan(config: Config, github: GitHub, ledger: Ledger, issue: int | None = None) -> list[dict]:
    return list(ranked_candidates(config, github, ledger, issue))


def ranked_candidates(
    config: Config, github: GitHub, ledger: Ledger, issue: int | None = None
) -> Iterator[dict]:
    if issue is not None and issue not in config.tickets:
        remote, comments = github.issue_with_comments(issue)
        yield {
            "issue": issue,
            "eligible": False,
            "selected": False,
            "reason": "Issue has no maintainer-approved local scope",
            "snapshot": issue_snapshot(remote, comments),
        }
        return

    rows = ledger.list()
    seen = {row["issue"]: row["status"] for row in rows}
    owned = {
        path.casefold(): row["issue"]
        for row in rows
        if row["status"] in RUNNING or row["pr_open"]
        for path in json.loads(row["paths"])
    }
    available = max(0, config.parallel - sum(row["status"] in RUNNING for row in rows))
    proposed: dict[str, int] = {}
    tickets = [config.tickets[issue]] if issue is not None else list(config.tickets.values())
    for ticket in sorted(tickets, key=lambda item: (-item.priority, item.number)):
        paths = {path.casefold() for path in ticket.paths}
        overlaps = {owned[path] for path in paths if path in owned}
        reason = None
        if ticket.number in seen:
            reason = f"Already recorded as {seen[ticket.number]}"
        elif ticket.stream not in config.enabled_streams:
            reason = "Issue stream is disabled in [priorities]"
        elif overlaps:
            reason = f"File scope reserved by issue #{min(overlaps)}"

        snapshot = None
        try:
            if reason is None:
                remote, comments, closed = github.candidate(ticket)
                snapshot = issue_snapshot(remote, comments)
                reason = eligible(ticket, remote, comments, closed)
                if reason is None:
                    if github.existing(ticket.branch):
                        reason = "A pull request already exists for the task branch"
                    else:
                        reason = github.open_work_conflict(ticket)
            elif issue is not None:
                remote, comments = github.issue_with_comments(issue)
                snapshot = issue_snapshot(remote, comments)
        except Blocked as exc:
            if issue is not None:
                raise
            reason = f"GitHub eligibility could not be verified: {exc}"

        selected = False
        selection_reason = None
        if reason is None:
            conflicts = {proposed[path] for path in paths if path in proposed}
            if conflicts:
                selection_reason = f"File scope overlaps higher-ranked issue #{min(conflicts)}"
            elif not available:
                selection_reason = "No development slot is available in this dispatch"
            else:
                selected = True
                available -= 1
                proposed.update(dict.fromkeys(paths, ticket.number))
        yield {
            "issue": ticket.number,
            "priority": ticket.priority,
            "stream": ticket.stream,
            "eligible": reason is None,
            "selected": selected,
            "reason": reason,
            "selection_reason": selection_reason,
            "paths": ticket.paths,
            "criteria": ticket.criteria,
            "snapshot": snapshot,
        }
