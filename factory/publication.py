"""Draft PR evidence derived from the reviewed tree and recorded checks."""

import re

from .policy import SECRET, Ticket, require
from .verification import MANDATORY_CHECKS


def text_block(lines: list[str]) -> str:
    text = "\n".join(lines)
    fence = "~" * max(3, max((len(run) + 1 for run in re.findall(r"~+", text)), default=0))
    return f"{fence}text\n{text}\n{fence}"


def draft_body(
    ticket: Ticket, tree: str, changes: dict[str, str], reviews: list[dict], checks: dict[str, dict]
) -> str:
    require(
        set(checks) == set(MANDATORY_CHECKS)
        and all(check.get("status") == "passed" and check.get("exit") == 0 for check in checks.values()),
        "Mandatory verification results are missing or failed",
    )
    require(bool(reviews) and reviews[-1]["verdict"] == "approve", "Draft requires independent approval")
    actions = {"A": "Added", "M": "Modified"}
    changes_text = "\n".join(f"- {actions[action]} `{name}`" for name, action in changes.items())
    checks_text = "\n".join(
        f"- {name}: passed"
        + (
            f" ({checks[name]['passed']} tests passed, {checks[name]['skipped']} skipped)"
            if "passed" in checks[name]
            else ""
        )
        for name in MANDATORY_CHECKS
    )
    findings = []
    for attempt, review in enumerate(reviews, 1):
        for item in review["findings"]:
            explanation = item["explanation"]
            correction = item["correction"]
            findings.append(
                f"Attempt {attempt} | {item['severity']} | {item['file']} | {item['location'][:120]}\n"
                f"{explanation[:240]}{'…' if len(explanation) > 240 else ''}\n"
                f"Recommended correction: {correction[:240]}{'…' if len(correction) > 240 else ''}"
            )
    review_text = text_block(findings) if findings else "The reviewer reported no findings."
    criteria = text_block([f"{index}. {item}" for index, item in enumerate(ticket.criteria, 1)])
    targets = ", ".join(f"`{name}`" for name in ticket.tests)
    body = (
        f"Refs #{ticket.number}\n\n"
        f"## Acceptance criteria\n\n{criteria}\n\n"
        f"## Implementation summary\n\n{changes_text}\n\nReviewed Git tree `{tree}`.\n\n"
        f"## Independent review\n\nClaude Code approved attempt {len(reviews)} with no unresolved findings.\n\n"
        f"{review_text}\n\n"
        f"## Local verification\n\n{checks_text}\n\nTargeted files: {targets}.\n\n"
        "## Known limitations\n\n"
        "Local checks cover the configured targets and repository fast checks. GitHub CI and human approval are separate gates.\n"
    )
    require(len(body) <= 60_000 and not SECRET.search(body), "Unsafe draft PR body")
    return body
