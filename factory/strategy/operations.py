"""Supervised coordination only. No task, path, command or consent is loaded as executable code."""

import re
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from factory.claude import ClaudeReviewer, require_subscription
from factory.policy import Blocked, Ticket, require, review_diff_bytes, safe_path, validate_findings
from factory.process import native_cli
from factory.reporting import USAGE_KEYS, safe_details

from .advisor import checked
from .delegation import fingerprint, inspect_work, record
from .store import Store, digest, encode


@dataclass(frozen=True)
class Delivery:
    """Operator-supplied public/synthetic review material, never a working-directory scan."""

    material: str
    checks: tuple[str, ...]
    passed: bool
    extra_interventions: int = 0
    additional_cost_usd: int | None = None

    def packet(self) -> str:
        require(self.passed is True and bool(self.checks), "Missing or failed verification")
        require(
            type(self.extra_interventions) is int and self.extra_interventions >= 0,
            "Invalid intervention count",
        )
        require(
            self.additional_cost_usd is None
            or (type(self.additional_cost_usd) is int and self.additional_cost_usd == 0),
            "No expenditure authorized",
        )
        review_diff_bytes(self.material)
        packet = encode(dict(material=self.material, checks=[checked(c, 500) for c in self.checks]))
        require(len(review_diff_bytes(packet)) <= 48000, "Narrow the public delivery")
        return packet


def subscription_review(role: str, paths: tuple, packet: str, timeout: int) -> dict:
    """Fresh, tool-disabled context for each discipline. Never transmit objective or journal."""
    focus = {
        "qa": "Check behavior, evidence, falsifiers, verification coverage and limitations.",
        "security": "Check privacy, scope, authorization, untrusted input and security regressions.",
    }[role]
    ticket = Ticket(
        0, "supervised", 0, paths, (focus, "Review only the supplied public evidence."), (), (), "", False
    )
    with TemporaryDirectory(prefix="ops-review-") as tmp:
        cwd = Path(tmp).resolve()
        exe = native_cli("claude")
        require_subscription(exe, cwd)
        result = ClaudeReviewer(exe, cwd).review(ticket, packet, timeout)
        return dict(result, reviewer_id="claude-" + uuid.uuid4().hex)


def _stage(store, key, code, role, binding, invoke):
    """Reserve before side effects. Resume durable returns, never replay ambiguous attempts."""
    history = store.history()
    identity = dict(key=key, code=code, role=role)
    previous = [
        e
        for e in history
        if e["kind"] in ("ops_reserved", "ops_result") and all(e[k] == v for k, v in identity.items())
    ]
    if previous:
        last = previous[-1]
        require(last["binding"] == binding, "Changed stage binding")
        require(last["kind"] == "ops_result", f"{code} {role} uncertain. Reconcile externally. No retry.")
        return last["result"]
    store.append("ops_reserved", expected=len(history), binding=binding, **identity)
    result = invoke()
    store.append("ops_result", expected=len(history) + 1, binding=binding, result=result, **identity)
    return result


def _remaining(task, history, key):
    start = next(
        e["utc"]
        for e in history
        if e["kind"] == "work" and e["key"] == key and e["code"] == task["code"] and e["action"] == "start"
    )
    elapsed = (datetime.now(UTC) - datetime.fromisoformat(start)).total_seconds()
    left = int(task["minutes"] * 60 - elapsed)
    require(0 <= elapsed and left > 0, "Assignment deadline or clock violation")
    return left


def coordinate(
    store: Store,
    proposal: dict,
    authorization: str,
    operator: str,
    assignments: dict[str, Callable],
    refresh: Callable,
    *,
    reviewer: Callable,
    permit: Callable,
    acceptance: Callable,
) -> dict:
    """Trusted supervisor API. Supply only individually authorized, fixed handlers.

    A handler receives the remaining seconds and returns a Delivery. It owns the supervised
    implementation and timeout. The live caller controls disclosures and acceptance.
    No discovery, serialized event, model output or receipt can supply a handler.
    """
    key = fingerprint(proposal)
    require(
        all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", v) for v in (operator, authorization)),
        "Supply operator and external authorization IDs",
    )
    checked(operator, 80)
    checked(authorization, 80)
    history = store.history()
    if not any(e["kind"] == "handoff" and e["key"] == key for e in history):
        require(fingerprint(refresh(proposal["objective"])) == key, "Stale proposal")
        store.append("handoff", expected=len(history), key=key, **proposal)
        history = store.history()
    board, tasks = inspect_work(history, key)
    require(bool(assignments) and assignments.keys() <= tasks.keys(), "Unknown or empty assignment")
    require(
        all(set(tasks[c]["needs"]) <= assignments.keys() for c in assignments),
        "Include all supervised dependencies",
    )
    binding = dict(key=key, operator=operator, authorization=authorization, codes=sorted(assignments))
    prior = next((e for e in history if e["kind"] == "ops_scope" and e["key"] == key), None)
    if prior:
        require(all(prior[k] == v for k, v in binding.items()), "Changed supervised scope")
    else:
        require(all(tasks[c]["state"] == "proposed" for c in assignments), "Existing handoff in progress")
        store.append("ops_scope", expected=len(history), **binding)

    def advance(code, action, proof=""):
        record(store, f"{key} {code} {action} {proof}", refresh, supervised=True)

    def process(task):
        code = task["code"]
        paths = tuple(task["paths"]) or ("research.md",)
        require(all(safe_path(p) for p in task["paths"]), "Outside supported supervised paths")
        for state, action, proof in (
            ("proposed", "approve", ""),
            ("approved", "eligible", authorization),
            ("eligible", "start", operator),
        ):
            if task["state"] == state:
                advance(code, action, proof)
                task = inspect_work(store.history(), key)[1][code]
        receipts = task["receipts"]
        require(
            task["state"] in ("running", "reviewed")
            and receipts.get("start") == operator
            and receipts.get("eligible") == authorization,
            "Mismatched supervised assignment",
        )
        require(fingerprint(refresh(board["objective"])) == key, "Stale handoff")

        def remaining():
            events = store.history()
            current = inspect_work(events, key)[1][code]
            require(
                current["state"] in ("running", "reviewed") and not current["reason"],
                "Assignment no longer active",
            )
            return _remaining(task, events, key)

        remaining()

        def owner():
            delivery = assignments[code](remaining())
            return dict(
                packet=delivery.packet(),
                interventions=delivery.extra_interventions,
                cost=delivery.additional_cost_usd,
            )

        delivery = _stage(store, key, code, "owner", digest(encode(binding).encode()), owner)
        packet = delivery["packet"]
        review_diff_bytes(packet)
        sha = digest(packet.encode())
        remaining()
        require(permit(code, sha) is True, "Public review digest not authorized")
        if "submit" not in receipts:
            advance(code, "submit", sha)
        else:
            require(receipts["submit"] == sha, "Submission changed")
        for role in ("qa", "security"):
            remaining()

            if role not in receipts:
                require(fingerprint(refresh(board["objective"])) == key, "Evidence changed before review")

            def review(role=role):
                result = reviewer(role, paths, packet, remaining())
                require(
                    isinstance(result, dict)
                    and result.get("verdict") in ("approve", "blocked", "changes_requested"),
                    "Bad reviewer verdict",
                )
                validate_findings(result.get("findings"), paths)
                identity = checked(result.get("reviewer_id"), 80)
                require(bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", identity)), "Missing reviewer identity")
                usage = result.get("usage", {})
                require(
                    isinstance(usage, dict) and all(type(n) is int and n >= 0 for n in usage.values()),
                    "Invalid usage",
                )
                receipt = dict(
                    verdict=result["verdict"],
                    findings=result["findings"],
                    reviewer_id=identity,
                    usage={k: n for k, n in usage.items() if k in USAGE_KEYS["reviewer"]},
                )
                if reviewer is subscription_review:
                    receipt["model"] = result["model"]
                return receipt

            result = _stage(store, key, code, role, sha, review)
            remaining()
            if result["verdict"] != "approve" or result["findings"]:
                advance(code, "block", f"{role} withheld approval. Preserve {sha}")
                return
            rid = digest(encode([key, code, role, sha, result]).encode())
            reviewer_id = result.get("reviewer_id")
            require(
                isinstance(reviewer_id, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", reviewer_id)),
                "Missing reviewer identity",
            )
            proof = f"{sha} {reviewer_id} {rid}"
            if role in receipts:
                require(receipts[role] == proof, "Unmatched review")
            else:
                advance(code, role, proof)
        remaining()
        require(fingerprint(refresh(board["objective"])) == key, "Evidence changed before acceptance")

        def accept():
            remaining()
            return checked(acceptance(code, sha), 200)

        receipt = _stage(store, key, code, "acceptance", sha, accept)
        remaining()
        require(fingerprint(refresh(board["objective"])) == key, "Evidence changed during acceptance")
        remaining()
        advance(code, "complete", receipt)

    # Packages need not be stored in dependency order. Unrelated packages can still progress.
    pending = set(assignments)
    stops = {}
    while pending:
        tasks = inspect_work(store.history(), key)[1]
        ready = [
            t for c, t in tasks.items() if c in pending and not t["reason"] and t["state"] != "completed"
        ]
        if not ready:
            break
        for task in ready:
            code = task["code"]
            pending.remove(code)
            try:
                process(task)
            except Blocked as exc:
                stops[code] = str(exc)
    return {**summary(store.history(), key), "stops": safe_details(stops)}


def summary(history, key):
    board, tasks = inspect_work(history, key)
    events = [e for e in history if e.get("key") == key]
    starts = [e for e in events if e["kind"] == "ops_reserved"]
    outcomes = [e for e in events if e["kind"] == "ops_result"]
    roles = {"qa", "security"}
    reviews = [e for e in outcomes if e["role"] in roles]
    usage = Counter()
    for event in reviews:
        usage.update(
            {
                k: v
                for k, v in event["result"].get("usage", {}).items()
                if k in USAGE_KEYS["reviewer"] and type(v) is int and v >= 0
            }
        )
    done = {(e["code"], e["role"]) for e in outcomes}
    unresolved = [e["code"] + "/" + e["role"] for e in starts if (e["code"], e["role"]) not in done]
    scope = [e for e in events if e["kind"] == "ops_scope"]
    elapsed = (
        (datetime.fromisoformat(events[-1]["utc"]) - datetime.fromisoformat(scope[0]["utc"])).total_seconds()
        if scope
        else None
    )
    deliveries = [e["result"] for e in outcomes if e["role"] == "owner"]
    scoped = scope[0]["codes"] if scope else []
    durations = {}
    for e in outcomes:
        start = next(t["utc"] for t in starts if t["code"] == e["code"] and t["role"] == e["role"])
        durations[e["code"] + "/" + e["role"]] = (
            datetime.fromisoformat(e["utc"]) - datetime.fromisoformat(start)
        ).total_seconds()
    return safe_details(
        dict(
            plan=key,
            stage_seconds=durations,
            revises=board["evidence"].get("revises"),
            objective=board["objective"],
            elapsed_to_last_event_s=elapsed,
            founder_authorizations=len(scope),
            founder_interventions_reported=len(scope) + sum(d["interventions"] for d in deliveries),
            # No provider billing evidence. The spending limit and operator attestations are separate.
            additional_cost_usd=None,
            operator_cost_usd={e["code"]: e["result"]["cost"] for e in outcomes if e["role"] == "owner"},
            authorized_usd=0,
            consultations_reserved=sum(e["role"] in roles for e in starts),
            review_cycles=len({e["code"] for e in starts if e["role"] in roles}),
            reviewer_tokens=dict(usage) or None,
            unresolved=unresolved,
            completed=sum(tasks[c]["state"] == "completed" for c in scoped),
            reviews=[
                dict(
                    package=e["code"],
                    role=e["role"],
                    verdict=e["result"]["verdict"],
                    findings=e["result"]["findings"],
                )
                for e in reviews
            ],
            packages={
                c: dict(state=t["state"], reason=t["reason"], digest=t["receipts"].get("submit"))
                for c, t in tasks.items()
            },
        )
    )


def overview(history, key=""):
    """Keep consultation accounting distinct from downstream review reservations."""
    if key:
        return encode(summary(history, key))
    plans = [e["key"] for e in history if e["kind"] == "ops_scope"]
    reserved = [e for e in history if e["kind"] == "reserved"]
    tokens = Counter()
    for e in history:
        if e["kind"] in ("result", "rejected"):
            tokens.update(
                {
                    k: v
                    for k, v in e.get("usage", {}).items()
                    if k in USAGE_KEYS["reviewer"] and type(v) is int and v >= 0
                }
            )
    totals = dict(
        advisory_reservations=len(reserved),
        advisory_reported_tokens=dict(tokens) or None,
        advisory_explicit_consents=sum(
            e["kind"] == "consent" and e.get("scope") == "single revision" for e in history
        ),
    )
    rows = [summary(history, k) for k in plans]
    scopes = [e for e in history if e["kind"] == "ops_scope"]
    # A corrected handoff can use the same external authorization. Count it once.
    authorizations = len({e["authorization"] for e in scopes})
    totals.update(
        founder_authorizations=authorizations,
        founder_interventions_reported=authorizations
        + sum(r["founder_interventions_reported"] - 1 for r in rows),
        completed=sum(r["completed"] for r in rows),
        review_cycles=sum(r["review_cycles"] for r in rows),
        consultations_reserved=len(reserved) + sum(r["consultations_reserved"] for r in rows),
        reviewer_tokens=dict(sum((Counter(r["reviewer_tokens"] or {}) for r in rows), Counter())) or None,
    )
    return encode(dict(totals=totals, plans=rows))
