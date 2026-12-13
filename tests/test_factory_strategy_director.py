import pytest

from factory.policy import Blocked
from factory.strategy.director import draft, jobs, latest, report, run
from factory.strategy.store import Store


def approve(prompt):
    return prompt.split("Type ")[-1].split(" to proceed")[0]


def result(role, packet, timeout):
    assert timeout == 150
    return {
        "result": {
            "finding": role + " evidence",
            "limitation": "limited series",
            "next_step": "verify",
            "outcome": "changes_requested" if role == "review" else "bounded",
        }
    }


def test_director_isolated_packets_and_restart(tmp_path):
    s = Store(tmp_path)
    s.append("note", text="private instructions")
    obj = draft(s, "public synthetic")
    requests = {}

    def send(role, payload, timeout):
        assert "private" not in str(payload)
        requests[role] = payload["analyses"]
        return result(role, payload, timeout)

    run(s, obj, approve, provider=send)
    assert list(requests) == ["science", "alternatives", "review"]
    assert not requests["science"] and not requests["alternatives"]
    assert set(requests["review"]) == {"science", "alternatives"}
    s = Store(tmp_path)
    before = s.history()
    assert "CHANGES REQUESTED" in report(s)
    with pytest.raises(Blocked):
        run(s, latest(before), approve, provider=send)
    assert s.history() == before


@pytest.mark.parametrize("failure", [RuntimeError, KeyboardInterrupt])
def test_unknown_delivery_never_repeated(tmp_path, failure):
    s = Store(tmp_path)
    obj = draft(s, "q")

    def interrupt(*args):
        raise failure()

    with pytest.raises((Blocked, KeyboardInterrupt)):
        run(s, obj, approve, provider=interrupt)
    again = Store(tmp_path)
    with pytest.raises(Blocked, match="Uncertain"):
        run(again, obj, approve, provider=result)
    assert len(jobs(again.history(), obj["key"])) == 1
    assert "BLOCKED" in report(again)


def test_stale_approval_and_race(tmp_path):
    s = Store(tmp_path)
    first = draft(s, "first")
    second = draft(s, "second")
    with pytest.raises(Blocked):
        run(s, first, approve, provider=result)
    with pytest.raises(Blocked):
        run(s, second, lambda _: "approve " + first["key"][:12], provider=result)

    def race(prompt):
        Store(tmp_path).append("note", text="interleaved")
        return approve(prompt)

    with pytest.raises(Blocked):
        run(s, second, race, provider=result)
    assert not jobs(s.history(), second["key"])


def test_budget_and_fresh_revision(tmp_path):
    s = Store(tmp_path)
    obj = draft(s, "first", 2)
    run(s, obj, approve, provider=result)
    assert "STOPPED" in report(s)
    assert "review" not in jobs(s.history(), obj["key"])
    with pytest.raises(Blocked):
        run(s, obj, approve, provider=result)
    later = draft(s, "new", 1, chat=True)
    assert not jobs(s.history(), later["key"])
    run(s, later, approve, provider=result)
    assert "strategy evidence" in report(s)
    assert "first" in report(s, True)
    with pytest.raises(Blocked):
        draft(s, "other", 4)


def test_resume_after_committed_result(tmp_path):
    s = Store(tmp_path)
    obj = draft(s, "q")

    def interleave(role, packet, timeout):
        if role == "science":
            Store(tmp_path).append("note", text="interleaving session")
        return result(role, packet, timeout)

    with pytest.raises(Blocked):
        run(s, obj, approve, provider=interleave)
    assert "BLOCKED" in report(Store(tmp_path))


def test_follow_up_and_new_review(tmp_path):
    from factory.strategy.director import follow_up

    s = Store(tmp_path)
    s.append("note", text="private note")
    run(s, draft(s, "evidence"), approve, provider=result)
    revised = follow_up(Store(tmp_path), "limit the claim", research=True)
    assert "review evidence" in revised["brief"]
    assert "private note" not in revised["brief"]
    assert not jobs(s.history(), revised["key"])
    run(s, revised, approve, provider=result)
    assert "3/3" in report(s)


def test_explicit_review_cannot_hide_uncertainty(tmp_path):
    s = Store(tmp_path)

    def mixed(role, packet, timeout):
        answer = result(role, packet, timeout)
        answer["result"]["outcome"] = "insufficient" if role == "science" else "bounded"
        return answer

    run(s, draft(s, "inconclusive"), approve, provider=mixed)
    assert "INSUFFICIENT" in report(s)


def test_interrupted_between_calls(tmp_path, monkeypatch):
    s = Store(tmp_path)
    original = s.append
    obj = draft(s, "progress")

    def suspend(kind, **kwargs):
        if kind == "reserved" and kwargs["role"] == "alternatives":
            raise KeyboardInterrupt
        return original(kind, **kwargs)

    monkeypatch.setattr(s, "append", suspend)
    with pytest.raises(KeyboardInterrupt):
        run(s, obj, approve, provider=result)
    resumed = Store(tmp_path)
    calls = []

    def send(role, packet, timeout):
        calls.append(role)
        return result(role, packet, timeout)

    run(resumed, obj, approve, provider=send)
    assert calls == ["alternatives", "review"]


def test_matching_unknown_rejected(tmp_path):
    s = Store(tmp_path)
    obj = draft(s, "scenario")
    s.append("reserved", role="science", key=obj["key"])
    with pytest.raises(Blocked):
        draft(s, "scenario")
