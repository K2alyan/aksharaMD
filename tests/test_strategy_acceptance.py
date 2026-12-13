"""Synthetic regression of the revision-four event shape. No user journal or model access."""

import json

import pytest

from factory.policy import Blocked
from factory.strategy import director
from factory.strategy.advisor import InvalidAnswer, parse, schema
from factory.strategy.cli import console
from factory.strategy.permissions import Session
from factory.strategy.store import Store

IDS = "ALT AUDIT CELL COST DIR ECON PORT REPLAY VALUE".split()
CARDS = {k: "Synthetic case" for k in IDS}


def response(role="science", **updates):
    content = dict(
        finding="Assess claims",
        limitation="Unknown",
        next_step="Execute a comparison",
        outcome="bounded",
        sources=["CELL"],
    )
    if role == "alternatives":
        content["packages"] = [
            dict(
                title=f"Case {i}",
                owner="QA",
                dependencies="fixture",
                acceptance="0 errors",
                stop="any error",
                reuse="replay",
                source="CELL",
            )
            for i in (1, 2)
        ]
    envelope = dict(
        type="result",
        subtype="success",
        is_error=False,
        modelUsage={"pinned": {}},
        structured_output=content | updates,
    )
    return parse(json.dumps(envelope).encode(), "pinned", role, CARDS)


def approve(prompt):
    return prompt.split("Type ")[-1].split(" to proceed")[0]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(
        director,
        "retrieve",
        lambda *_: {
            k: dict(summary=v, classification="public", source="synthetic", sha="0" * 64)
            for k, v in CARDS.items()
        },
    )
    return Store(tmp_path)


def test_appended_reference_counts_toward_finding_limit():
    room = 2200 - len(" [CELL]")
    assert len(response(finding="x" * room)["result"]["finding"]) == 2200
    with pytest.raises(InvalidAnswer):
        response(finding="x" * (room + 1))


@pytest.mark.parametrize("separator", ["/", "\\"])
def test_path_separator_requires_explicit_consent(store, separator):
    session = Session.authorize(lambda _: "allow")
    obj = director.draft(store, "folder" + separator + "name", 1, chat=True)
    with pytest.raises(Blocked, match="No approval"):
        director.run(store, obj, lambda _: "", session=session, provider=lambda *_: pytest.fail("sent"))
    assert session.remaining == 5


def test_rejected_science_uses_remaining_budget_once(store):
    for i in range(3):
        director.draft(store, f"Prior {i}", 1, chat=True)
    obj = director.draft(store, "Prioritize existing capabilities with independent review")
    assert obj["revision"] == 4
    calls = []

    def provider(role, payload, timeout):
        calls.append(role)
        if role == "science":
            return response(finding="Wrong [UNLISTED]")
        if role == "review":
            assert "UNLISTED" not in str(payload)
            assert "Evidence-only fallback" in payload["analyses"]["science"]["limitation"]
            assert len(payload["analyses"]["alternatives"]["packages"]) == 2
        return response(role)

    director.run(store, obj, approve, provider=provider)
    assert calls == ["science", "alternatives", "review"]
    history = store.history()
    rejected = next(e for e in history if e["kind"] == "rejected")
    assert rejected["response_sha"] and rejected["reason"] == "Unrecognized evidence reference"
    assert "UNLISTED" not in str(history)
    assert "INSUFFICIENT" in director.report(store)
    assert "Separate approval" in director.concise(store)
    with pytest.raises(Blocked):
        director.run(Store(store.path.parent), obj, approve, provider=provider)
    assert history == store.history()


def test_group_citations_expand_only_valid_members():
    assert "[CELL][AUDIT]" in response(finding="Fact [CELL, AUDIT]")["result"]["finding"]
    for wrong in ("[CELL, OTHER]", "[OTHER]", "[]", "[CELL", "[[CELL]]", "[1]"):
        with pytest.raises(InvalidAnswer):
            response(finding=wrong)
    with pytest.raises(InvalidAnswer):
        response(sources=["FAKE"])
    assert schema("review", CARDS)["properties"]["sources"]["items"]["enum"] == sorted(IDS)
    assert "[CELL]" in response()["result"]["finding"]


def test_invalid_packages_block_review(store):
    obj = director.draft(store, "Test case")
    calls = []

    def send(role, packet, timeout):
        calls.append(role)
        if role == "alternatives":
            return response(role, packages=[{}, {}])
        return response()

    director.run(store, obj, approve, provider=send)
    assert calls == ["science", "alternatives"]
    assert "STOPPED" in director.report(store)
    with pytest.raises(Blocked):
        director.run(store, obj, approve, provider=send)
    assert len(calls) == 2


def test_valid_result_resumes_after_interruption(store, monkeypatch):
    obj = director.draft(store, "Objective")
    append = store.append

    def pause(kind, **kw):
        if kind == "reserved" and kw["role"] == "review":
            raise KeyboardInterrupt
        return append(kind, **kw)

    monkeypatch.setattr(store, "append", pause)
    calls = []

    def send(role, packet, timeout):
        calls.append(role)
        return response(role, limitation="Limits")

    with pytest.raises(KeyboardInterrupt):
        director.run(store, obj, approve, provider=send)
    before = store.history()
    monkeypatch.setattr("factory.strategy.cli.run", lambda *a, **kw: pytest.fail("unexpected consultation"))
    turns = iter(["/session", "allow", "/ask Other topic", "", "/quit"])
    console(store, read=lambda _: next(turns), write=lambda _: None)
    assert store.history() == before
    director.run(Store(store.path.parent), obj, approve, provider=send)
    assert calls == ["science", "alternatives", "review"]


def test_replacement_does_not_approve_new_consultation(store, monkeypatch):
    def guarded_run(store, obj, read):
        director.run(store, obj, read, provider=lambda *_: pytest.fail("unexpected consultation"))

    monkeypatch.setattr("factory.strategy.cli.run", guarded_run)
    obj = director.draft(store, "Interrupted")
    store.append("result", key=obj["key"], role="science", packet_sha="synthetic", **response())
    with pytest.raises(Blocked, match="/resume"):
        director.draft(store, "Another topic")
    turns = iter(["/research Another topic", "replace", "", "/quit"])
    console(store, read=lambda _: next(turns), write=lambda _: None)
    history = store.history()
    current = director.latest(history)
    assert current["brief"] == "Another topic"
    assert not director.jobs(history, current["key"])
    assert list(director.jobs(history, obj["key"])) == ["science"]


def test_generated_action_does_not_force_follow_up_consent(store):
    session = Session.authorize(lambda _: "allow")

    def chat(*args):
        return response()

    def unexpected(_):
        pytest.fail("Unexpected per-turn consent")

    obj = director.draft(store, "Priorities", 1, chat=True)
    director.run(store, obj, unexpected, provider=chat, session=session)
    follow = director.follow_up(store, "Explain those measures")
    assert "Execute" not in follow["brief"]
    director.run(store, follow, unexpected, provider=chat, session=session)
    with pytest.raises(Blocked, match="No approval"):
        director.run(
            store,
            director.follow_up(store, "Execute the proposal"),
            lambda _: "no",
            provider=chat,
            session=session,
        )
    assert session.remaining == 3


def test_ordinary_turn_omits_archive_and_history(store, monkeypatch):
    from factory.strategy import cli

    def run(store, obj, read):
        director.run(store, obj, approve, provider=lambda *_: response())

    monkeypatch.setattr(cli, "run", run)
    prompts = iter(["/ask test", "/follow more", "/quit"])
    output = []
    console(store, lambda _: next(prompts), output.append)
    assert len(output) == 3
    assert "Assess claims" in output[-1]
    assert not any(
        any(
            x in line
            for x in (
                "Previous revisions",
                "Sources in scope",
                "calls charged",
                "Previous question:",
                "Checkpoint",
            )
        )
        for line in output
    )


def test_legacy_unknown_science_stays_blocked_until_external_reconciliation(store):
    from factory.strategy.store import digest, encode

    for i in range(3):
        director.draft(store, f"Prior {i}", 1, chat=True)
    obj = director.draft(store, "Rank improvement proposals")
    assert obj["revision"] == 4
    ticket = dict(
        role="science", key=obj["key"], packet_sha=digest(encode(director.packet_for(obj, {}, ())).encode())
    )
    store.append("consent", key=obj["key"], scope="single revision")
    store.append("reserved", **ticket)
    store.append("unknown", **ticket)
    calls = []

    def send(role, packet, timeout):
        calls.append(role)
        return response(role)

    with pytest.raises(Blocked, match="Uncertain"):
        director.run(store, obj, approve, provider=send)
    assert not calls
    # External, supervised attestation. No automatic migration of ambiguous deliveries.
    store.append(
        "rejected", reason="Unrecognized evidence reference", basis="synthetic owner report", **ticket
    )
    director.run(store, obj, approve, provider=send)
    assert calls == ["alternatives", "review"]
    assert sum(e["kind"] == "reserved" for e in store.history()) == 3
    follow = director.follow_up(store, "How certain are the results?")
    assert "INSUFFICIENT" in follow["brief"] and "Science answer unavailable" in follow["brief"]


def test_concise_preserves_adverse_verdict(store):
    director.run(
        store,
        director.draft(store, "Discuss", 1, chat=True),
        approve,
        provider=lambda *_: response(outcome="changes_requested"),
    )
    assert "CHANGES REQUESTED" in director.concise(store)
