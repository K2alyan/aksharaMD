"""Structured event hygiene and read-only operational summaries."""

from __future__ import annotations

from collections import Counter
from typing import Protocol

from .policy import SECRET

REDACTED = "[REDACTED]"
RAW_FIELDS = {"stdout", "stderr", "raw_output", "command_output", "output", "prompt", "diff", "transcript"}
USAGE_KEYS = {
    "builder": ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"),
    "reviewer": ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"),
}
CHECK_FIELDS = ("exit", "duration_ms", "passed", "skipped", "failure")
TASK_FIELDS = (
    "issue",
    "priority",
    "status",
    "branch",
    "started",
    "ended",
    "corrections",
    "head",
    "pr_url",
    "ci_status",
    "failure",
)


def redact_text(value: str) -> str:
    return SECRET.sub(REDACTED, value)


def safe_details(value):
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            redact_text(key): safe_details(item)
            for key, item in value.items()
            if key.casefold() not in RAW_FIELDS
        }
    if isinstance(value, (tuple, list)):
        return [safe_details(item) for item in value]
    return value


def verification_summary(details: dict) -> dict:
    status = details.get("status")
    if status is None:
        if details.get("failure") or details.get("exit") not in (None, 0):
            status = "failed"
        elif details.get("exit") == 0:
            status = "passed"
    return {"status": status, **{key: details[key] for key in CHECK_FIELDS if key in details}}


class _ReportSource(Protocol):
    def report_records(self, issue: int | None = None) -> tuple[list[dict], list[dict]]:
        """Return the tasks and events in a single read-only snapshot."""


def report(ledger: _ReportSource, issue: int | None = None) -> dict:
    tasks, events = ledger.report_records(issue)
    summaries = {}
    for task in tasks:
        summary = {key: task[key] for key in TASK_FIELDS}
        summary.update(usage={"codex": {}, "claude": {}}, review=None, verification={}, ci_checks={})
        summaries[task["issue"]] = summary

    for event in events:
        summary = summaries[event["issue"]]
        stage, details = event["stage"], event["details"]
        if stage in USAGE_KEYS:
            usage = details.get("usage")
            if isinstance(usage, dict):
                totals = summary["usage"]["codex" if stage == "builder" else "claude"]
                for key in USAGE_KEYS[stage]:
                    count = usage.get(key)
                    if type(count) is int and count >= 0:
                        totals[key] = totals.get(key, 0) + count
            if stage == "reviewer" and "verdict" in details:
                findings = details.get("findings")
                summary["review"] = {
                    "verdict": details["verdict"],
                    "findings_count": len(findings) if isinstance(findings, list) else 0,
                }
        elif stage == "verification" and isinstance(details.get("check"), str):
            summary["verification"][details["check"]] = verification_summary(details)
        elif stage == "ci":
            summary["ci_checks"] = details

    counts = Counter(task["status"] for task in tasks)
    return {
        "issue": issue,
        "task_count": len(tasks),
        "status_counts": dict(sorted(counts.items())),
        "open_pr_count": sum(bool(task["pr_open"] and task["pr_number"]) for task in tasks),
        "tasks": list(summaries.values()),
    }
