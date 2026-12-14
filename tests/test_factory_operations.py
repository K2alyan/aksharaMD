"""Supervised Director integration. No live providers, scheduler, issues or publication."""

import json

import pytest

from factory.policy import Blocked
from factory.strategy.delegation import fingerprint, package
from factory.strategy.operations import Delivery, coordinate, overview
from factory.strategy.store import Store


def job(code, **kw):
    return package(code, "operator", code, 10, "criteria", "test", "failed", **kw)


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path)
    plan = dict(
        objective="synthetic",
        evidence={},
        limit="no spending",
        packages=[
            job("DEV", needs=["R"], paths=["tests/test_probe.py"]),
            job("R"),
            job("hold", hold="not allowed"),
        ],
    )
    calls = []

    def reviewer(role, paths, packet, timeout):
        assert "synthetic" not in packet and 0 < timeout <= 600
        calls.append(role)
        return dict(verdict="approve", reviewer_id=role, findings=[], usage={"input_tokens": 3})

    def work(code):
        def run(timeout):
            calls.append(code)
            return Delivery("safe", ("one passed",), True, additional_cost_usd=0)

        return run

    def run(**options):
        args = dict(
            store=store,
            proposal=plan,
            authorization="founder",
            operator="engineer",
            assignments={k: work(k) for k in ("DEV", "R", "hold")},
            refresh=lambda obj: plan,
            reviewer=reviewer,
            permit=lambda c, sha: True,
            acceptance=lambda code, sha: "ok-" + sha,
        )
        return coordinate(**{**args, **options})

    return store, plan, calls, run


def test_once_and_summary(setup):
    store, plan, calls, run = setup
    result = run()
    assert result["completed"] == 2
    assert result["additional_cost_usd"] is None and result["authorized_usd"] == 0
    assert result["packages"]["hold"]["reason"] == "not allowed"
    assert result["consultations_reserved"] == 4 and result["reviewer_tokens"] == {"input_tokens": 12}
    assert result["founder_interventions_reported"] == 1
    assert run(store=Store(store.path.parent)) == result
    assert calls == ["R", "qa", "security", "DEV", "qa", "security"]
    assert json.loads(overview(store.history()))["plans"][0]["completed"] == 2
    with pytest.raises(Blocked, match="Changed supervised"):
        run(operator="different")


@pytest.mark.parametrize("role", ["owner", "qa", "security", "acceptance"])
def test_crash_after_reservation_never_replays(role, setup, monkeypatch):
    store, plan, calls, run = setup
    append = store.append

    def crash(kind, **kw):
        if kind == "ops_reserved" and kw["role"] == role:
            append(kind, **kw)
            raise KeyboardInterrupt
        return append(kind, **kw)

    monkeypatch.setattr(store, "append", crash)
    with pytest.raises(KeyboardInterrupt):
        run()
    count = len(calls)
    report = run(store=Store(store.path.parent))
    assert report["unresolved"] == ["R/" + role] and "uncertain" in report["stops"]["R"]
    assert report["completed"] == 0 and len(calls) == count


@pytest.mark.parametrize("role", ["owner", "qa", "security", "acceptance"])
def test_crash_after_commit_resumes_once(role, setup, monkeypatch):
    store, plan, calls, run = setup
    append = store.append

    def crash(kind, **kw):
        event = append(kind, **kw)
        if kind == "ops_result" and kw["role"] == role:
            raise KeyboardInterrupt
        return event

    monkeypatch.setattr(store, "append", crash)
    with pytest.raises(KeyboardInterrupt):
        run()
    assert run(store=Store(store.path.parent))["completed"] == 2
    assert calls == ["R", "qa", "security", "DEV", "qa", "security"]


def test_denial_blocks_dependents_but_not_unrelated(setup):
    store, plan, calls, run = setup
    plan["packages"][2]["hold"] = ""

    def review(role, paths, packet, timeout):
        return dict(verdict="blocked" if calls[-1] == "R" else "approve", reviewer_id=role, findings=[])

    result = run(reviewer=review)
    assert result["packages"]["R"]["state"] == "blocked"
    assert result["packages"]["hold"]["state"] == "completed"
    assert calls == ["R", "hold"]


@pytest.mark.parametrize("reviewer", ["engineer", "same"])
def test_self_and_shared_review_rejected(setup, reviewer):
    store, plan, calls, run = setup

    def review(*args):
        return dict(verdict="approve", reviewer_id=reviewer, findings=[])

    result = run(reviewer=review)
    assert result["stops"] and not result["completed"]
    assert "DEV" not in calls


def test_stale_scope(setup):
    store, plan, calls, run = setup
    with pytest.raises(Blocked, match="Stale"):
        run(refresh=lambda _: dict(plan, objective="different"))
    assert not calls and not store.history()


def test_bad_delivery_has_no_review_or_retry(setup):
    store, plan, calls, run = setup

    def fail(timeout):
        calls.append("failure")
        return Delivery("material", ("failed",), False)

    for _ in range(2):
        assert run(assignments={"R": fail})["completed"] == 0
    assert calls == ["failure"]
    assert json.loads(overview(store.history(), fingerprint(plan)))["reviewer_tokens"] is None


def test_manual_bypass_and_resume_without_digest_clearance(setup):
    from factory.strategy.delegation import record

    store, plan, calls, run = setup
    with pytest.raises(Blocked, match="dependencies"):
        run(assignments={"DEV": lambda _: None})
    assert "digest" in run(permit=lambda *_: False)["stops"]["R"]
    assert calls == ["R"]
    with pytest.raises(Blocked, match="supervisor"):
        record(store, f"{fingerprint(plan)} R submit " + "a" * 64, lambda _: plan)
    assert run(permit=lambda *_: False)["completed"] == 0 and calls == ["R"]
    assert run()["completed"] == 2


def test_change_during_owner_prevents_review(setup):
    store, plan, calls, run = setup
    result = run(refresh=lambda _: dict(plan, objective="changed") if calls else plan)
    assert "before review" in result["stops"]["R"] and calls == ["R"]


def test_change_during_acceptance_prevents_completion(setup):
    store, plan, calls, run = setup

    def accept(code, sha):
        calls.append("changed")
        return "ok"

    result = run(
        refresh=lambda _: dict(plan, objective="changed") if "changed" in calls else plan, acceptance=accept
    )
    assert "during acceptance" in result["stops"]["R"] and result["completed"] == 0


def test_stop_during_acceptance_refresh(setup):
    from factory.strategy.delegation import record

    store, plan, calls, run = setup

    def refresh(_):
        if calls[-1:] == ["security"]:
            record(store, f"{fingerprint(plan)} R block stopped", lambda _: plan)
        return plan

    result = run(refresh=refresh, acceptance=lambda *_: pytest.fail("accepted after stop"))
    assert result["packages"]["R"]["state"] == "blocked"
    assert result["completed"] == 0


def test_no_duplicate_authorizations_or_private_material_in_console(setup):
    from factory.strategy.cli import console

    store, plan, calls, run = setup
    run()
    plan["objective"] = "revised"
    run()
    lines = iter(["/ops", "/quit"])
    output = []
    console(store, lambda _: next(lines), output.append)
    report = json.loads(output[-1])
    totals = report["totals"]
    assert totals["founder_interventions_reported"] == 1
    assert totals["consultations_reserved"] == 8 and totals["completed"] == 4
    assert totals["reviewer_tokens"] == {"input_tokens": 24}
    assert "one passed" not in output[-1] and "safe" not in output[-1]
    assert all(v >= 0 for item in report["plans"] for v in item["stage_seconds"].values())


def test_authorization_checked_before_journal_and_results_minimized(setup):
    store, plan, calls, run = setup
    with pytest.raises(Blocked):
        run(authorization="ghp_" + "a" * 40)
    assert not store.history()

    def review(role, *_):
        return dict(reviewer_id=role, verdict="approve", findings=[], raw_output="hidden-content")

    assert run(reviewer=review)["completed"] == 2
    assert "hidden-content" not in str(store.history())
