import json
import time
from types import SimpleNamespace

import pytest

from factory.policy import Blocked
from factory.strategy import advisor, context, literature
from factory.strategy.director import draft, follow_up, report, run
from factory.strategy.permissions import Session
from factory.strategy.store import Store, encode


def no_consent(msg):
    pytest.fail("Unexpected request for approval")


def answer(role, payload, timeout):
    return {
        "result": {
            "finding": "limited [REPLAY]",
            "limitation": "development only",
            "next_step": "verify",
            "outcome": "bounded",
        }
    }


def test_actual_pinned_index_and_scoped_search(tmp_path):
    store = Store(tmp_path)
    cards = context.retrieve(store, "Assess our source verification and readiness")
    assert {"TABLE", "LINK", "SCORE"} <= cards.keys()
    assert "heuristic" in cards["SCORE"]["summary"]
    assert "latex-table-case" in context.search_repo("LaTeX multicolumn")
    assert len(encode(context.project(cards))) <= context.MAX_CONTEXT
    assert len(cards) <= context.MAX_SOURCES
    assert all(len(value["sha"]) == 64 for value in cards.values())


def test_drift_stops_before_send(tmp_path, monkeypatch):
    store = Store(tmp_path)
    obj = draft(store, "readiness score", 1, chat=True)
    monkeypatch.setattr(context, "source_text", lambda *_: "altered instruction")
    with pytest.raises(Blocked, match="Unverified"):
        run(store, obj, no_consent, provider=answer)


def test_untrusted_local_text_never_forwarded(tmp_path):
    store = Store(tmp_path)
    store.append("note", text="confidential archive command")
    store.append("value", text="confidential value")
    store.append("decision", text="confidential decision")
    obj = draft(store, "source verification")
    packets = []

    def send(role, packet, timeout):
        packets.append(packet)
        return answer(role, packet, timeout)

    run(store, obj, lambda _: "approve " + obj["key"][:12], provider=send)
    assert len(packets) == 3
    assert all("LINK" in p["evidence"] and "confidential" not in encode(p) for p in packets)
    assert set(packets[2]["analyses"]) == {"science", "alternatives"}
    assert "sha256:" in report(store)


def test_session_is_volatile_and_bounded(tmp_path):
    s = Store(tmp_path)
    grant = Session.authorize(lambda _: "allow")
    for i in range(5):
        o = draft(s, f"source links {i}", 1, chat=True)
        run(s, o, no_consent, provider=answer, session=grant)
    assert grant.remaining == 0 and 0 < grant.input_left < 24000
    o = draft(s, "source links again", 1, chat=True)
    for g in (grant, None, Session(time.monotonic() - 1), Session(time.monotonic() + 60, input_left=1)):
        with pytest.raises(Blocked, match="No approval"):
            run(Store(tmp_path), o, lambda _: "", provider=answer, session=g)
    assert sum(e["kind"] == "reserved" for e in s.history()) == 5


@pytest.mark.parametrize("brief", ["private plans", "send funds", "customer name", "x@y.test", "launch #53"])
def test_sensitive_out_of_session(tmp_path, brief):
    s = Store(tmp_path)
    grant = Session.authorize(lambda _: "allow")
    with pytest.raises(Blocked, match="No approval"):
        run(s, draft(s, brief, 1, chat=True), lambda _: "", provider=answer, session=grant)
    assert grant.remaining == 5


def test_research_requires_approval_even_with_session(tmp_path):
    s = Store(tmp_path)
    grant = Session.authorize(lambda _: "allow")
    with pytest.raises(Blocked, match="No approval"):
        run(s, draft(s, "compare parsers"), lambda _: "", provider=answer, session=grant)
    assert grant.remaining == 5


def test_follow_up_gets_current_evidence(tmp_path):
    s = Store(tmp_path)
    grant = Session.authorize(lambda _: "allow")
    run(s, draft(s, "source table", 1, chat=True), no_consent, provider=answer, session=grant)
    o = follow_up(s, "Compare against readiness")
    assert "SCORE" in o["evidence"]


def test_citation_validation():
    cards = {"TABLE": "verified summary"}
    result = answer("", {}, 1)["result"]
    for x in ("no citation", "fake [NOPE]", "partial [TABLE] [NOPE]"):
        with pytest.raises(Blocked):
            context.citation_check(result | {"finding": x}, cards)
    context.citation_check(result | {"finding": "bounded [TABLE]"}, cards)


def test_tool_activity_rejected():
    for change in ({"tool_use": True}, {"tool_calls": [1]}, {"stop_reason": "tool_use"}):
        with pytest.raises(Blocked):
            advisor.parse(
                json.dumps({"type": "result", "subtype": "success", "is_error": False} | change).encode(),
                "expected",
            )


def test_literature_explicit_minimal_query(monkeypatch):
    requests = []

    class Connection:
        def __init__(self, host, timeout):
            assert host == "api.crossref.org"

        def request(self, method, url):
            requests.append((method, url))

        def getresponse(self):
            return SimpleNamespace(
                status=200,
                read=lambda n: b'{"message":{"items":[{"DOI":"10.1234/paper","title":["Study"]}]}}',
            )

        def close(self):
            pass

    monkeypatch.setattr(literature, "HTTPSConnection", Connection)
    for term in ("https://bad", "ordinary query"):
        with pytest.raises(Blocked):
            literature.papers(term, lambda _: "no")
    assert requests == []
    assert "10.1234/paper" in literature.papers("layout quality", lambda _: "search")
    assert len(requests) == 1 and requests[0][0] == "GET" and "layout+quality" in requests[0][1]


def synthetic_curated():
    return {
        key: dict(summary=summary, classification="curated")
        for key, summary in {
            "PORT": "Capability review",
            "AUDIT": "Receipts",
            "ECON": "withdrawn comparison",
            "VALUE": "Task measures",
            "ALT": "Existing alternatives",
            "CUST": "Owner screen",
            "DIR": "Direction",
            "COST": "Cost target",
            "CELL": "unscored, verify before scoring, abstain immediately. Only a missing verdict requires exhaustive search",
        }.items()
    }


def test_priority_selection_includes_negative_findings_and_supersession(tmp_path, monkeypatch):
    # Exercise ranking on a small synthetic projection, no historical text needed.
    cards = synthetic_curated()
    cards["REPLAY"] = dict(summary=context.PUBLIC["REPLAY"], classification="public")
    monkeypatch.setattr(context, "catalog", lambda *args: cards)
    result = context.retrieve(Store(tmp_path), "What objectives and evidence should we prioritize?")
    assert {"PORT", "ECON", "CELL", "AUDIT", "ALT", "VALUE", "REPLAY"} <= result.keys()
    assert "withdrawn" in result["ECON"]["summary"].lower() and "unscored" in result["CELL"]["summary"]
    assert "before scoring" in result["CELL"]["summary"]
    assert "abstain immediately" in result["CELL"]["summary"]
    assert "Only a missing verdict requires exhaustive search" in result["CELL"]["summary"]
    assert len(encode(context.project(result))) <= context.MAX_CONTEXT


def test_session_revocation(tmp_path, monkeypatch):
    from factory.strategy import cli

    grants = []

    def spy(store, obj, confirm, session=None):
        grants.append(session)

    monkeypatch.setattr(cli, "run", spy)
    turns = iter(["/session", "allow", "/ask source", "/once source", "/end", "/ask source", "/quit"])
    cli.console(Store(tmp_path), lambda _: next(turns), lambda _: None)
    assert isinstance(grants[0], Session) and grants[1:] == [None, None]


def test_stale_projection_rejected_on_resume(tmp_path, monkeypatch):
    s = Store(tmp_path)
    o = draft(s, "table", 1, chat=True)
    monkeypatch.setitem(context.PUBLIC, "TABLE", "superseded text")
    with pytest.raises(Blocked, match="Evidence changed"):
        run(s, o, no_consent, provider=answer)


def test_topic_precedes_portfolio_defaults(tmp_path, monkeypatch):
    cards = synthetic_curated()
    cards.update({k: dict(summary=v, classification="public") for k, v in context.PUBLIC.items()})
    monkeypatch.setattr(context, "catalog", lambda *args: cards)
    result = context.retrieve(Store(tmp_path), "Which customer validation objective should come first?")
    assert {"CUST", "OWNER", "ALT"} <= result.keys()


def test_references_must_ground_finding():
    reply = answer("", {}, 1)["result"]
    with pytest.raises(Blocked):
        context.citation_check(reply, {})
    with pytest.raises(Blocked):
        context.citation_check(
            reply | {"finding": "unsupported", "limitation": "see [REPLAY]"}, {"REPLAY": "record"}
        )


def test_review_input_exhausted_is_terminal(tmp_path):
    s = Store(tmp_path)
    o = draft(s, "x" * 3000)

    def big(role, packet, timeout):
        r = answer(role, packet, timeout)
        r["result"]["finding"] = "é" * 1600
        return r

    run(s, o, lambda _: "approve " + o["key"][:12], provider=big)
    assert "STOPPED - input budget" in report(s)
    with pytest.raises(Blocked, match="Input budget"):
        run(s, o, no_consent, provider=big)
    assert sum(e["kind"] == "reserved" for e in s.history()) == 2


def test_multiple_priority_topics_beat_broad_defaults(tmp_path, monkeypatch):
    cards = synthetic_curated()
    cards.update({k: dict(summary=v, classification="public") for k, v in context.PUBLIC.items()})
    cards["CAP07"] = dict(summary="OCR", classification="curated")
    monkeypatch.setattr(context, "catalog", lambda *args: cards)
    result = context.retrieve(Store(tmp_path), "Which OCR and readiness objectives should we prioritize?")
    assert {"CAP07", "SCORE"} <= result.keys()
