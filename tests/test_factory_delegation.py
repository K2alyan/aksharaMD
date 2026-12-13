"""Offline delegation acceptance. No network, worker or publisher."""

from unittest.mock import Mock

import pytest

from factory.adapters import GitHub
from factory.policy import Blocked
from factory.state import Ledger
from factory.strategy import delegation as work
from factory.strategy.cli import console
from factory.strategy.store import Store


def issue(n, title):
    return dict(
        number=n,
        title=title,
        body="Prior evidence",
        comments=0,
        updated_at="v1",
        state="open",
        labels=[],
        assignees=[],
    )


@pytest.fixture
def desk(tmp_path, monkeypatch):
    github = object.__new__(GitHub)
    issues = [issue(71, "Conversion replay"), issue(219, "Scorer thresholds")]

    def get(path, *, paginate=False):
        if path == "issues?state=all&per_page=100":
            return [issues, [{"pull_request": {}}]]
        if paginate:
            return [[]]
        return next(i for i in issues if path == f"issues/{i['number']}")

    monkeypatch.setattr(github, "_request", Mock(side_effect=get))
    store = Store(tmp_path / "advisory")
    ledger = Ledger(tmp_path / "operational")

    def refresh(title):
        return work.propose(store, title, github, ledger)

    return store, refresh, github, ledger


def save(store, refresh, goal="D-04 source-linked evidence"):
    p = refresh(goal)
    work.register(store, p, lambda _: "plan", lambda _: None)
    return work.fingerprint(p)


def test_console_preview_confirmation_and_restart(desk, monkeypatch):
    store, refresh, github, ledger = desk
    monkeypatch.setattr(work, "GitHub", lambda _: github)
    monkeypatch.setattr(work, "Ledger", lambda _: ledger)
    store.append("note", text="private local note")
    commands = iter(["/delegate D-04 confidential-example", "no", "/work", "/quit"])
    output = []
    console(store, lambda _: next(commands), output.append)
    assert len(store.history()) == 1
    assert "No engineering handoffs." in output
    key = save(store, refresh)
    original = store.history()
    again = Store(store.path.parent)
    assert key == save(again, refresh)
    assert again.history() == original
    text = work.progress(again.history())
    assert "#71 open" in text and "no maintainer-approved local scope" in text
    assert "tests/test_conversion_fidelity.py" in text
    assert "Outside factory write policy" in text and "negative evidence" in text
    assert "private local note" not in text
    assert "confidential-example" not in str(github._request.call_args_list)
    assert not ledger.file.exists()


def test_real_planner_retains_hold_and_reads_comments(desk):
    store, refresh, github, _ = desk
    p = refresh("Scorer thresholds #219")
    package = p["packages"][1]
    assert package["hold"] and package["paths"] == [
        "tests/test_aggregate_olmocr.py",
        "tests/test_olmocr_hygiene.py",
    ]
    assert "issues/219/comments" in str(github._request.call_args_list)
    with pytest.raises(Blocked, match="Separate"):
        refresh("#219 experimental evidence")
    assert refresh("#71")["packages"][1]["hold"]
    with pytest.raises(Blocked):
        refresh("#888")
    github._request.return_value = []
    github._request.side_effect = None
    with pytest.raises(Blocked):
        refresh("new objective")
    assert not store.history()


def test_dependency_and_two_independent_reviews(desk):
    store, refresh, _, ledger = desk
    key = save(store, refresh)

    def event(text):
        return work.record(Store(store.path.parent), key + " " + text, refresh)

    for code in ["D-04", "R-01", "R-02", "R-03"]:
        event(code + " approve")
    with pytest.raises(Blocked, match="custody"):
        event("R-02 eligible external")
    with pytest.raises(Blocked, match="Waiting"):
        event("R-03 eligible external")
    event("R-02 block originals unavailable")
    for code in ("R-01", "D-04"):

        def step(action):
            return event(code + " " + action)

        with pytest.raises(Blocked):
            step("start dev")
        step("eligible supervised-record")
        step("start dev")
        with pytest.raises(Blocked):
            step("start dev")
        with pytest.raises(Blocked):
            step("submit invalid")
        sha = ("a" if code == "R-01" else "c") * 64
        step("submit " + sha)
        with pytest.raises(Blocked):
            step("qa " + sha + " DEV review1")
        if code == "D-04":
            with pytest.raises(Blocked, match="already used"):
                step("qa " + sha + " qa1 review1R-01")
        step("qa " + sha + " qa1 review1" + code)
        for bad in [
            "complete human",
            "security " + sha + " qa1 other",
            "security " + sha + " other review1" + code,
            "security " + "b" * 64 + " other review2",
        ]:
            with pytest.raises(Blocked):
                step(bad)
        assert "reviewed" in step("security " + sha + " sec1 review2" + code)
        assert "completed" in step("complete human-acceptance")
    assert "eligible" in event("R-03 eligible approval")
    assert "R-02 blocked" in work.progress(store.history())
    assert not ledger.file.exists()


def test_stale_approval_conflict_and_stops(desk):
    store, refresh, _, _ = desk
    a = save(store, refresh)
    b = save(store, refresh, "D-04 independent")
    for key in (a, b):
        work.record(store, key + " D-04 approve", refresh)
        with pytest.raises(Blocked, match="changed"):
            work.record(store, key + " D-04 eligible approval", lambda _: refresh("Other issue"))
        work.record(store, key + " D-04 eligible approval", refresh)
    work.record(store, a + " D-04 start dev", refresh)
    with pytest.raises(Blocked, match="Overlapping"):
        work.record(store, b + " D-04 start dev", refresh)
    work.record(store, a + " D-04 block budget exhausted", refresh)
    with pytest.raises(Blocked):
        work.record(store, a + " D-04 complete receipt", refresh)


def test_ordinary_discovery_and_race(desk):
    store, refresh, _, _ = desk
    p = refresh("Assess table relationships")
    assert p["packages"][1]["needs"] == ["R-01"]
    assert "TABLE" in str(p["evidence"]).upper()

    def race(_):
        store.append("note", text="separate session")
        return "plan"

    with pytest.raises(Blocked, match="Session changed"):
        work.register(store, p, race, lambda _: None)
    assert not any(e["kind"] == "handoff" for e in store.history())
