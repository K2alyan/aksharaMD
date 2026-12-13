"""Local, read-only engineering discovery. Never send objective text to GitHub."""

import re

from factory.adapters import GitHub
from factory.planner import plan
from factory.policy import SECRET, issue_snapshot, load_config, require
from factory.reporting import report
from factory.resources import source_text
from factory.state import Ledger

from .context import ROOT, catalog, retrieve
from .store import Store, digest

REPLAY = "benchmarks/conversion_fidelity/"
REUSE = ("docs/conversion-fidelity/design.md", "tests/test_conversion_fidelity.py")


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z][a-z0-9]{3,}", text.lower())) - set(
        "this that with from into have then when what should would using existing before after".split()
    )


def discover(store: Store, objective: str, github: GitHub, ledger: Ledger) -> dict:
    config = load_config(ROOT / "factory/config.toml")
    requested = {int(n) for n in re.findall(r"#([1-9][0-9]{0,8})\b", objective)}
    require(len(requested) <= 1, "Select at most one explicit issue")
    replay = bool(re.search(r"\b(?:d-04|rp-04|conversion replay|experimental evidence)\b", objective, re.I))
    require(not (requested and replay), "Separate an explicit issue from the replay objective")
    cards = retrieve(store, objective)
    sources = {k: v for k, v in cards.items() if v["classification"] == "public"}
    if replay:
        repo = catalog(store, ROOT)
        sources = {k: repo[k] for k in ("REPLAY", "PARSER", "TABLE")}
    if not sources:
        repo = catalog(store, ROOT)
        sources = {k: repo[k] for k in ("CLAIMS", "PARSER")}
    files = {v["source"]: v["sha"] for v in sources.values()}
    if replay:
        for path in REUSE:
            content = source_text(ROOT, path)
            require(bool(content), f"Missing replay implementation or test: {path}")
            files[path] = digest((content or "").replace("\r\n", "\n").encode())
    # One fixed, bounded repository read. Rank locally, never transmit strategy text.
    issues = github.issue_inventory()
    require(requested <= issues.keys(), "Referenced issue missing from GitHub inventory")
    terms = words(objective)
    if replay:
        terms.update(("replay", "provenance", "artifact", "custody", "conversion", "receipt"))
    scores = {}
    for number, issue in issues.items():
        title = words(issue["title"])
        body = words(issue["body"] or "")
        common = terms & (title | body)
        if common or number in requested:
            scores[number] = (
                number in requested,
                len(common) + 2 * len(terms & title) + 5 * len(common & {"replay", "custody", "receipt"}),
                number,
            )
    matches = []
    for number in sorted(scores, key=scores.__getitem__, reverse=True)[:3]:
        remote, comments = github.issue_with_comments(number)
        require(
            all(remote[k] == issues[number][k] for k in ("title", "body", "state", "updated_at")),
            "Issue changed during planning",
        )
        snapshot = issue_snapshot(remote, comments)
        # Use the real planner on the identical observed snapshot. No candidate is ever claimed.
        row = plan(config, github, ledger, number)[0]
        require(row["snapshot"] == snapshot, "Issue changed during eligibility check")
        tasks = report(ledger, number)["tasks"]
        matches.append(
            dict(
                number=number,
                state=remote["state"],
                snapshot=snapshot,
                selected=row["selected"],
                title=" ".join(remote["title"].split())[:140]
                if remote["title"].isprintable() and not SECRET.search(remote["title"])
                else "(title withheld)",
                terms=sorted(terms & words(remote["title"] + " " + (remote["body"] or "")))[:8],
                reason=row["reason"] or row.get("selection_reason") or "planner eligible only",
                tracked=tasks[0]["status"] if tasks else "unrecorded",
            )
        )
    ticket = config.tickets.get(next(iter(requested), 0))
    return dict(
        replay=replay,
        files=files,
        count=len(issues),
        matches=matches,
        reuse=[v["summary"] for v in sources.values()][:3],
        scoped=ticket.number if ticket else None,
        unscoped=bool(requested and not ticket),
    )
