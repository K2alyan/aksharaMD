"""Serial advisory DAG. A saved decision is never permission to send data."""

import time
from collections.abc import Callable

from factory.policy import Blocked, require

from .advisor import InvalidAnswer, checked, consult
from .context import preview, project, references, retrieve
from .permissions import MAX_INPUT, Session
from .store import Store, digest, encode

RESEARCH = {"science": (), "alternatives": (), "review": ("science", "alternatives")}
CHAT = {"strategy": ()}
VERSION = "advisory-v1"


def draft(
    store: Store,
    brief: str,
    budget: int = 3,
    *,
    chat: bool = False,
    confirm_replace: Callable[[str], str] | None = None,
) -> dict:
    require(type(budget) is int and 1 <= budget <= 3, "Budget must be one to three consultations")
    history = store.history()
    for prior in history:
        if prior["kind"] == "objective" and prior["brief"] == brief.strip():
            prior_jobs = jobs(history, prior["key"])
            require(
                all(x["kind"] == "result" for x in prior_jobs.values()),
                "Matching brief has an uncertain delivery",
            )
            require(
                not prior_jobs or not status(prior, prior_jobs).startswith("PENDING"),
                "Use /resume for unfinished work" if prior == latest(history) else "Superseded unfinished brief",
            )
    rev = 1 + sum(e["kind"] == "objective" for e in history)
    spec = {
        "revision": rev,
        "brief": checked(brief, 3200),
        "budget": budget,
        "mode": "chat" if chat else "research",
        "policy": VERSION,
        "evidence": retrieve(store, brief),
    }
    # Only the latest revision can resume. Protect progress before appending a new objective.
    active = latest(history)
    if active:
        items = jobs(history, active["key"])
        if items and status(active, items).startswith("PENDING"):
            prompt = (
                f"Revision {active['revision']} has unfinished research. Replacing it ends /resume "
                "even if you decline the next consultation. Prior charges and results remain. "
                "Type replace to end recovery or press Enter to keep it: "
            )
            require(
                confirm_replace is not None and confirm_replace(prompt).strip() == "replace",
                "Use /resume for unfinished work",
            )
    return store.append("objective", expected=len(history), key=digest(encode(spec).encode()), **spec)


def latest(events: list[dict]) -> dict:
    return next((e for e in reversed(events) if e["kind"] == "objective"), {})


def jobs(events: list[dict], key: str) -> dict:
    return {
        e["role"]: e
        for e in events
        if e.get("key") == key and e["kind"] in ("reserved", "result", "unknown", "rejected")
    }


def follow_up(store: Store, text: str, *, research: bool = False) -> dict:
    """Compose an inspectable next turn solely from the last shareable exchange."""
    events = store.history()
    prior = latest(events)
    require(bool(prior), "No earlier consultation")
    items = jobs(events, prior["key"])
    role = "strategy" if prior["mode"] == "chat" else "review"
    require(items.get(role, {}).get("kind") == "result", "No completed response to follow up")
    reply = items[role]["result"]
    caveat = "Science answer unavailable. " if items.get("science", {}).get("kind") == "rejected" else ""
    context = (
        f"Previous question: {prior['brief'][-600:]} | "
        f"{caveat}Prior response ({status(prior, items)}): {reply['finding'][:350]} | "
        f"Limit: {reply['limitation'][:350]}"
    )
    brief = f"{context} | Founder: {checked(text, 1000)}"
    return draft(store, brief, 3 if research else 1, chat=not research)


def describe(obj: dict) -> str:
    roles = CHAT if obj["mode"] == "chat" else RESEARCH
    return (
        f"Revision {obj['revision']} [{obj['key'][:12]}] - {obj['mode']}\n"
        f"{obj['brief']}\nBudget {obj['budget']} calls. Roles: {', '.join(roles)}. "
        "Stop after review, uncertainty, or exhaustion."
    )


def usable(job: dict) -> bool:
    return job["kind"] == "result" or (job["kind"] == "rejected" and job["role"] == "science")


def evidence_only() -> dict:
    return {
        "finding": "No validated science answer. Assess original evidence directly. Check source identity, denominators, abstentions and unmeasured outcomes.",
        "limitation": "Evidence-only fallback. No scientific clearance or completed model analysis.",
        "next_step": "Independently challenge the proposed measures and dependencies.",
        "outcome": "insufficient",
    }


def analysis(job: dict) -> dict:
    return evidence_only() if job["kind"] == "rejected" else job["result"]


def packet_for(obj: dict, items: dict, deps: tuple) -> dict:
    return {
        "brief": checked(obj["brief"], 3200),
        "evidence": project(obj.get("evidence", {})),
        "analyses": {d: analysis(items[d]) for d in deps},
    }


def fits(obj: dict, items: dict) -> bool:
    roles = CHAT if obj["mode"] == "chat" else RESEARCH
    for role, deps in roles.items():
        if role not in items:
            return len(encode(packet_for(obj, items, deps)).encode()) <= MAX_INPUT
    return True


def run(
    store: Store,
    obj: dict,
    confirm: Callable[[str], str],
    *,
    provider=consult,
    session: Session | None = None,
) -> None:
    """Require fresh interactive confirmation, including after interrupted sessions."""
    history = store.history()
    require(bool(obj) and obj == latest(history), "Select the current objective")
    key = obj["key"]
    spec = {k: obj[k] for k in ("revision", "brief", "budget", "mode", "policy")}
    cards = obj.get("evidence", {})
    if "evidence" in obj:
        spec["evidence"] = cards
        require(cards == retrieve(store, obj["brief"]), "Evidence changed. Prepare a fresh brief.")
    require(obj["policy"] == VERSION and key == digest(encode(spec).encode()), "Changed objective")
    roles = CHAT if obj["mode"] == "chat" else RESEARCH
    current = jobs(history, key)
    require(
        all(usable(j) for j in current.values()),
        "Uncertain delivery. No automatic retry. Reconcile externally.",
    )
    require(len(current) < min(len(roles), obj["budget"]), "Complete or budget exhausted. No new calls.")
    require(fits(obj, current), "Input budget exceeded. Start a narrower revision.")
    # On interruption, show any prior answers that would be forwarded to review.
    prior_outputs = "".join(role + ": " + encode(analysis(item)) + "\n" for role, item in current.items())
    challenge = "approve " + key[:12]
    prompt = (
        describe(obj)
        + "\n"
        + prior_outputs
        + preview(cards)
        + "\nSend this brief, listed evidence summaries and applicable research outputs to Claude? "
        "Use only authorized, public or synthetic summaries. No archive or private history. "
        "No tools or actions. Advisory only.\nType " + challenge + " to proceed: "
    )
    initial = packet_for(obj, {}, ())
    scoped = session is not None and "evidence" in obj and session.eligible(obj, initial)
    if not scoped:
        require(confirm(prompt).strip() == challenge, "No approval. No data sent.")
    store.append("consent", expected=len(history), key=key, scope="session" if scoped else "single revision")
    offset = len(history) + 1
    for role, deps in roles.items():
        if role in current:
            continue
        if len(current) >= obj["budget"]:
            break
        require(all(d in current and usable(current[d]) for d in deps), "Missing dependency")
        if not fits(obj, current):
            break
        packet = packet_for(obj, current, deps)
        if scoped and session:
            session.consume(obj, packet)
        ticket = {"key": key, "role": role, "packet_sha": digest(encode(packet).encode())}
        # Commit the charge before sending. A crash leaves an uncertain delivery, never a retry.
        store.append("reserved", expected=offset, **ticket)
        started = time.monotonic()
        try:
            reply = provider(role, packet, 150)
        except InvalidAnswer as exc:
            current[role] = store.append(
                "rejected",
                expected=offset + 1,
                **ticket,
                **exc.receipt,
                elapsed_seconds=round(time.monotonic() - started, 2),
            )
            offset += 2
            if role != "science":
                break
            continue
        except Blocked as exc:
            store.append("unknown", expected=offset + 1, **ticket)
            raise Blocked(f"Consultation withheld ({exc}). Charged once, no automatic retry.") from None
        except Exception:
            store.append("unknown", expected=offset + 1, **ticket)
            raise Blocked(
                "Delivery unresolved. Charged once and stopped. Check the provider receipt."
            ) from None
        current[role] = store.append(
            "result",
            expected=offset + 1,
            **ticket,
            **reply,
            elapsed_seconds=round(time.monotonic() - started, 2),
        )
        offset += 2


def status(obj: dict, items: dict) -> str:
    if any(j["kind"] == "rejected" and not usable(j) for j in items.values()):
        return "STOPPED - response rejected. No automatic retry."
    if any(not usable(j) for j in items.values()):
        return "BLOCKED - uncertain delivery"
    final = items.get("review" if obj["mode"] == "research" else "strategy")
    if final:
        outcomes = {analysis(j)["outcome"] for j in items.values()}
        # Never erase a dissenting role's evidence gap.
        if "changes_requested" in outcomes:
            return "CHANGES REQUESTED - withhold conclusion"
        if "insufficient" in outcomes:
            return "INSUFFICIENT - unresolved evidence"
        return "COMPLETE - bounded advice"
    if len(items) >= obj["budget"]:
        return "STOPPED - budget exhausted before review"
    if not fits(obj, items):
        return "STOPPED - input budget exceeded before review. Start a narrower revision."
    return "PENDING - fresh confirmation required"


def packages(items: dict) -> list[str]:
    rows = items.get("alternatives", {}).get("result", {}).get("packages", [])
    lines = []
    for i, row in enumerate(rows, 1):
        source = " [" + row["source"] + "]" if "source" in row else ""
        lines.extend(
            [
                f"P{i} | {row['title']}{source} | {row['owner']}",
                "Reuse: " + row["reuse"],
                "Depends on: " + row["dependencies"],
                "Accept: " + row["acceptance"],
                "Stop: " + row["stop"],
                "Authority: advisory only. Separate approval required before action.",
            ]
        )
    return lines


def concise(store: Store, *, opening: bool = False) -> str:
    events = store.history()
    obj = latest(events)
    if opening:
        suffix = f"Last revision {obj['revision']}." if obj else "New session."
        return (
            "AksharaMD | " + suffix + " /session to authorize chat, /report for details, /help for commands."
        )
    if not obj:
        return "No consultation yet."
    items = jobs(events, obj["key"])
    lines = packages(items)
    if lines:
        lines.insert(0, "Proposed packages. Review disposition applies to every item.")
    for j in items.values():
        if j["kind"] == "rejected":
            lines.append(j["role"] + " withheld: " + j["reason"])
    last = items.get("strategy") or items.get("review")
    if last and last["kind"] == "result":
        answer = last["result"]
        lines.extend([answer["finding"], "Limit: " + answer["limitation"], "Next: " + answer["next_step"]])
    if obj["mode"] == "research" or not status(obj, items).startswith("COMPLETE"):
        lines.append(status(obj, items))
    if not obj.get("evidence"):
        lines.append("No matched evidence.")
    return "\n".join(lines)


def report(store: Store, all_versions: bool = False) -> str:
    history = store.history()
    lines = ["AksharaMD | Local strategy - no execution authority"]
    if any(e["kind"] == "archive" for e in history):
        lines.extend(
            [
                "Checkpoint 008 - verified historical snapshot, no permissions imported.",
                "Constructed examples support internal consistency only. Use /archive to inspect locally.",
            ]
        )
        docs = store.documents()
        lines.append(
            f"{len(docs) - 1} historical records. Later session decisions supersede old proposal wording."
        )
        for name, raw in docs.items():
            if name == "sessions/008.md":
                for line in raw.splitlines():
                    if line.startswith(("RP-04 |", "RP-05 |", "RP-06 |", "Independent challenge |")):
                        lines.append("  " + "".join(c for c in line if c.isprintable()))
            if name.startswith("roadmap/") or name == "R90-approval-r2.md":
                title = next(
                    (line.lstrip("# ") for line in raw.splitlines() if line.startswith("## ")),
                    raw.partition("\n")[0],
                )
                lines.append(name + " | " + "".join(c for c in title if c.isprintable()))
    for kind in ("value", "decision", "note"):
        entries = [e for e in history if e["kind"] == kind]
        for e in entries if all_versions else entries[-1:]:
            lines.append(f"{kind} {e['utc']} | {e['text']}")
    objectives = [e for e in history if e["kind"] == "objective"]
    for obj in objectives if all_versions else objectives[-1:]:
        items = jobs(history, obj["key"])
        lines.extend([describe(obj), f"{len(items)}/{obj['budget']} calls charged - {status(obj, items)}"])
        if obj.get("evidence"):
            lines.append("Sources in scope (verify interpretation locally)\n" + references(obj["evidence"]))
            if "CELL" in obj["evidence"]:
                lines.append(
                    "Scope: the bundle gap blocks this table's scoring only. Independent research can proceed."
                )
        elif "evidence" in obj:
            lines.append("No matched sources. Treat the answer as ungrounded discussion.")
        lines.extend(packages(items))
        for role, j in items.items():
            lines.append(f"{role} | {j['kind']} - {j['packet_sha'][:12]}")
            if j["kind"] == "rejected":
                lines.append(j["reason"] + "; no answer accepted.")
            if j["kind"] == "result":
                r = j["result"]
                lines.extend(
                    [
                        "Disposition: " + r["outcome"],
                        r["finding"],
                        "Limit: " + r["limitation"],
                        "Next: " + r["next_step"],
                    ]
                )
        if "review" in items and items["review"]["kind"] == "result":
            lines.append("Director | " + status(obj, items) + ". " + items["review"]["result"]["next_step"])
            lines.append("No operational approval. /revise TEXT starts a new bounded review.")
    if not all_versions and len(objectives) > 1:
        lines.append("Previous revisions (/history for details)")
        for prev in objectives[:-1]:
            lines.append(f"r{prev['revision']} | {status(prev, jobs(history, prev['key']))}")
    return "\n".join(lines)
