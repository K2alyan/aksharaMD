"""Local handoffs only. No event in this module can claim a task or invoke a worker."""

import re
from collections.abc import Callable

from factory.adapters import GitHub
from factory.policy import Blocked, load_config, require, safe_path
from factory.state import Ledger

from .advisor import checked
from .context import ROOT
from .discovery import REPLAY, discover
from .store import MANIFEST, Store, digest, encode, unpack

CONTRACT = "RP-04-evidence-contract.md"
LIMIT = (
    "Synthetic controls show internal consistency only. No human, population, clinical or comparative claims."
)
GATE = "Advisory only. Autonomous gate closed. No spending, publication, merge or execution authority."


def package(code, owner, title, minutes, acceptance, verify, stop, *, paths=(), needs=(), hold=""):
    return dict(
        code=code,
        owner=owner,
        title=title,
        minutes=minutes,
        acceptance=acceptance,
        verify=verify,
        stop=stop,
        paths=list(paths),
        needs=list(needs),
        hold=hold,
        kind="development" if paths else "research",
    )


def assignments(objective: str, evidence: dict) -> list[dict]:
    if evidence["replay"]:
        return [
            package(
                "D-04",
                "Evidence engineering",
                "Validate synthetic attempt receipts around replay v1",
                90,
                "Keep benchmarks/conversion_fidelity/__main__.py and checks.py unchanged. Bind frozen study, source, "
                "method, environment, opening and closure to an independently supplied index digest. "
                "Rehash report and exact artifact roster. Reject duplicate keys, empty checks, stale "
                "receipts, links, traversal and mismatches. Keep authentic failing checks as negative "
                "evidence. Account for interrupted attempts and retries. Unknown costs block savings only.",
                "Synthetic fixtures only. Run tests/test_conversion_fidelity.py plus the new suite. "
                "Demonstrate one valid negative, one missing opening, one interrupted retry, one mutated "
                "artifact and one self-signed receipt. Compare with unmodified v1 checks and hashes.",
                "Stop on replay schema changes, need for real inputs, missing trust anchor or scope expansion.",
                paths=(REPLAY + "evidence.py", "tests/test_conversion_evidence.py"),
            ),
            package(
                "R-01",
                "Scientific evaluation",
                "Assess receipt coverage against existing replay",
                45,
                "Map every proposed receipt check to an existing assertion or an uncovered failure. "
                "Contrast a pre-attempt binding with post-hoc hashes and a manifest-only alternative.",
                "Provide a source-linked gap table and one falsifier per gap. Desk review only.",
                "Stop before running parsers or opening historical inputs.",
            ),
            package(
                "R-02",
                "Independent evidence custodian",
                "Reconcile original case provenance",
                45,
                "Account for every original slot, retry, exclusion and missing receipt. Never backfill custody.",
                "Reconstruct the frozen roster and compare original digests through an independent channel.",
                "Leave unbound evidence unscored. No historical generation or savings claim.",
                hold="Requires separate rights, original artifacts and named independent custody.",
            ),
            package(
                "R-03",
                "Independent evaluation",
                "Reconcile synthetic enforcement results",
                30,
                "Each gap maps to a passing control or an explicit residual limitation.",
                "Compare accepted and rejected cases against the frozen expected outcomes.",
                "Withhold endorsement on any unexplained admission.",
                needs=("D-04", "R-01"),
            ),
        ]
    research = package(
        "R-01",
        "Product research",
        "Compare existing behavior for " + objective,
        45,
        "Cite two independent observations, one limitation and one competing approach. "
        "Recommend reuse, change or abstention with a measurable falsifier.",
        "Reconcile repository sources and issue snapshots. Desk review only.",
        "Stop on insufficient sources or required new data.",
    )
    if evidence["scoped"]:
        ticket = load_config(ROOT / "factory/config.toml").tickets[evidence["scoped"]]
        development = package(
            "DEV",
            "Supervised engineering",
            f"Evaluate existing #{ticket.number} scope",
            90,
            " ".join(ticket.criteria),
            "Confirm issue dependencies and run " + ", ".join(ticket.tests),
            "Stop on changed issue snapshot, conflict or failing independent checks.",
            paths=ticket.paths,
            needs=("R-01",),
            hold=evidence["matches"][0]["reason"] if not evidence["matches"][0]["selected"] else "",
        )
    else:
        path = "tests/test_objective_" + digest(objective.encode())[:12] + ".py"
        development = package(
            "DEV",
            "Supervised engineering",
            "Characterize current behavior for " + objective,
            60,
            "Add one synthetic positive and one negative control for the approved research criterion. "
            "Identify the incumbent and demonstrate the failure before proposing any replacement.",
            "Run " + path + " and the existing affected suite. Supply the exact outcomes and diff.",
            "Stop if equivalent coverage exists, ownership overlaps, or production edits are needed.",
            paths=(path,),
            needs=("R-01",),
            hold=evidence["matches"][0]["reason"] if evidence["unscoped"] else "",
        )
    return [research, development]


def propose(store: Store, objective: str, github: GitHub, ledger: Ledger) -> dict:
    objective = checked(objective, 500)
    evidence = discover(store, objective, github, ledger)
    if evidence["replay"]:
        documents = store.documents()
        evidence["contract"] = (
            unpack(documents[MANIFEST].encode())[CONTRACT] if CONTRACT in documents else "unavailable locally"
        )
    return dict(
        objective=objective, evidence=evidence, packages=assignments(objective, evidence), limit=LIMIT
    )


def fingerprint(proposal: dict) -> str:
    # Unrelated issue additions do not invalidate previously scoped packages.
    evidence = {k: v for k, v in proposal["evidence"].items() if k != "count"}
    return digest(encode({**proposal, "evidence": evidence}).encode())[:16]


def register(store: Store, proposal: dict, read: Callable, write: Callable) -> None:
    history = store.history()
    key = fingerprint(proposal)
    if any(e["kind"] == "handoff" and e["key"] == key for e in history):
        write(progress(history, key))
        return
    event = dict(kind="handoff", key=key, **proposal)
    write(progress(history + [event], key))
    require(
        read("Type plan to confirm this objective for local planning only: ").strip() == "plan",
        "No objective saved",
    )
    store.append("handoff", expected=len(history), key=key, **proposal)
    write("Objective confirmed. Packages remain proposed. Use /work for progress.")


def inspect_work(history: list[dict], key: str) -> tuple[dict, dict]:
    board = next((e for e in history if e["kind"] == "handoff" and e["key"] == key), None)
    if board is None:
        raise Blocked("Unknown handoff")
    tasks = {p["code"]: dict(p, state="proposed", receipts={}) for p in board["packages"]}
    for e in history:
        if e["kind"] == "work" and e["key"] == key:
            task = tasks[e["code"]]
            task["state"] = e["state"]
            task["receipts"][e["action"]] = e["proof"]
    for task in tasks.values():
        unmet = [n for n in task["needs"] if tasks[n]["state"] != "completed"]
        task["reason"] = task["hold"] or ("Waiting for " + ", ".join(unmet) if unmet else "")
        if task["state"] == "blocked":
            task["reason"] = task["receipts"]["block"]
    return board, tasks


def progress(history: list[dict], key: str = "") -> str:
    if not key:
        keys = [e["key"] for e in history if e["kind"] == "handoff"]
        return "\n\n".join(progress(history, k) for k in keys) or "No engineering handoffs."
    board, tasks = inspect_work(history, key)
    evidence = board["evidence"]
    lines = [
        key + " | " + board["objective"],
        GATE,
        board["limit"],
        f"GitHub snapshot: {evidence['count']} issues. Text matches only, verify ownership before edits.",
        "Eligibility and progress are owner attestations. Stop at the time limit or on a failed review.",
    ]
    for m in evidence["matches"]:
        lines.append(
            f"#{m['number']} {m['state']} {m['title']} | {', '.join(m['terms'])} | "
            f"{m['reason']} | ledger {m['tracked']} | {m['snapshot'][:12]}"
        )
    if not evidence["matches"]:
        lines.append("No lexical match. This does not rule out existing work.")
    for path, sha in evidence["files"].items():
        lines.append(f"Reuse {path} @ {sha[:12]}")
    lines.extend(evidence["reuse"])
    if "contract" in evidence:
        lines.append(CONTRACT + " | " + evidence["contract"])
    lines.append("Independent QA and cybersecurity acceptance required on the same submitted digest.")
    for priority, task in enumerate(tasks.values(), 1):
        state = task["state"]
        reason = task["reason"]
        lines.extend(
            [
                f"P{priority} {task['code']} {state} | {task['owner']} | {task['title']}",
                f"{task['kind']} | {task['minutes']} min maximum, $0 | requires "
                + (", ".join(task["needs"]) or "no other package"),
                "Proposed writes: " + (", ".join(task["paths"]) or "none (desk review)"),
                "Accept: " + task["acceptance"],
                "Verify: " + task["verify"],
                "Stop: " + task["stop"],
            ]
        )
        if any(not safe_path(path) for path in task["paths"]):
            lines.append("Outside factory write policy. Separate supervised scope required.")
        if reason:
            lines.append("Blocked: " + reason)
        for action, receipt in task["receipts"].items():
            lines.append(action + " | " + receipt)
    return "\n".join(lines)


def record(store: Store, text: str, refresh: Callable, *, supervised: bool = False) -> str:
    """Record operator attestations. A receipt is a reference, never verified execution authority."""
    fields = checked(text, 400).split(maxsplit=3)
    require(len(fields) >= 3, "Use /work PLAN PACKAGE ACTION [evidence reference]")
    key, code, action = fields[:3]
    proof = fields[3] if len(fields) == 4 else ""
    history = store.history()
    board, tasks = inspect_work(history, key)
    require(code in tasks, "Unknown package")
    managed = any(e["kind"] == "ops_scope" and e["key"] == key and code in e["codes"] for e in history)
    require(managed == supervised or action == "block", "Use the responsible supervisor for this assignment")
    task = tasks[code]
    state, receipts = task["state"], task["receipts"]
    require(action not in receipts, "Already recorded")
    if action == "approve":
        require(state == "proposed" and not proof, "Approval takes no extra text")
        target = "approved"
        proof = "Package approved for planning only"
    elif action == "block":
        require(state not in ("completed", "blocked") and bool(proof), "Supply the stop reason")
        target = "blocked"
    elif action in ("eligible", "start"):
        require(
            state == ("approved" if action == "eligible" else "eligible"), "Approval or eligibility missing"
        )
        require(not task["reason"], task["reason"])
        require(
            bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", proof)),
            "Reference the external supervised authorization or responsible operator ID",
        )
        require(
            fingerprint(refresh(board["objective"])) == key,
            "Evidence or issue status changed. Re-plan before starting.",
        )
        if action == "start":
            for e in history:
                if e["kind"] != "handoff":
                    continue
                _, existing = inspect_work(history, e["key"])
                for other in existing.values():
                    if other["state"] in ("running", "reviewed"):
                        require(
                            not {p.casefold() for p in other["paths"]}.intersection(
                                p.casefold() for p in task["paths"]
                            ),
                            "Overlapping active scope",
                        )
        target = "eligible" if action == "eligible" else "running"
    elif action == "submit":
        require(
            state == "running" and bool(re.fullmatch("[a-f0-9]{64}", proof)),
            "Supply the SHA-256 of the verified deliverable and checks",
        )
        target = "running"
    elif action in ("qa", "security"):
        require(state == "running" and "submit" in receipts, "Submit the verified deliverable first")
        parts = proof.split()
        require(
            len(parts) == 3
            and parts[0] == receipts["submit"]
            and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", part) for part in parts[1:]),
            "Approval requires the matching SHA-256, independent reviewer ID and receipt ID",
        )
        other = receipts.get("security" if action == "qa" else "qa")
        require(parts[1].casefold() != receipts["start"].casefold(), "Owner cannot review")
        require(
            all(
                e["proof"].split()[-1].casefold() != parts[2].casefold()
                for e in history
                if e["kind"] == "work" and e["action"] in ("qa", "security")
            ),
            "Review receipt already used",
        )
        if other:
            require(
                parts[1].casefold() != other.split()[1].casefold(),
                "Separate reviewers and receipts required",
            )
        target = "reviewed" if other else "running"
    elif action == "complete":
        require(
            state == "reviewed" and bool(proof), "Both independent reviews and acceptance receipt required"
        )
        target = "completed"
    else:
        raise Blocked("Use approve, eligible, start, submit, qa, security, complete or block")
    store.append("work", expected=len(history), key=key, code=code, action=action, proof=proof, state=target)
    return f"{key} {code} | {target} | {GATE}"


def live_proposal(store: Store, objective: str) -> dict:
    """Share read-only issue discovery and the same ledger with supervised coordination."""
    from factory.__main__ import state_directory

    return propose(store, objective, GitHub(ROOT), Ledger(state_directory()))


def command(store: Store, cmd: str, text: str, read: Callable, write: Callable) -> None:
    def refresh(objective):
        return live_proposal(store, objective)

    if cmd == "/delegate":
        if not text:
            from .director import jobs, latest, status

            history = store.history()
            prior = latest(history)
            require(
                bool(prior) and status(prior, jobs(history, prior["key"])).startswith("COMPLETE"),
                "No cleared consultation. Supply an explicit founder objective.",
            )
            text = prior["brief"]
        register(store, refresh(text), read, write)
    elif len(text.split()) <= 1:
        write(progress(store.history(), text))
    else:
        write(record(store, text, refresh))
