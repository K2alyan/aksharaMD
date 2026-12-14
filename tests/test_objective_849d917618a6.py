"""OPS-001. Contrast a rejected review and an independent, accepted delivery."""

import json

from factory.strategy.cli import console
from factory.strategy.delegation import package
from factory.strategy.operations import Delivery, coordinate
from factory.strategy.store import Store


def test_report_retains_rejection_without_charging_or_counting_it_twice(tmp_path):
    store = Store(tmp_path)
    work = ["declined", "accepted"]
    plan = dict(
        objective="Synthetic reporting check",
        evidence={},
        limit="no spend",
        packages=[package(k, "analyst", k, 5, "compare", "check", "stop") for k in work],
    )
    calls = []

    def reviewer(role, paths, packet, timeout):
        calls.append(role)
        verdict = "blocked" if "declined" in packet else "approve"
        return dict(reviewer_id=role, verdict=verdict, findings=[], usage={"output_tokens": 2})

    for _ in range(2):
        coordinate(
            Store(store.path.parent),
            plan,
            "one-scope",
            "analyst",
            {k: lambda seconds, label=k: Delivery(label, ("checked",), True) for k in work},
            lambda _: plan,
            reviewer=reviewer,
            permit=lambda *_: True,  # In-memory synthetic test adapter only.
            acceptance=lambda code, sha: "fixture-" + sha,
        )

    lines = iter(["/ops", "/quit"])
    output = []
    console(Store(store.path.parent), lambda _: next(lines), output.append)
    report = json.loads(output[-1])
    (row,) = report["plans"]
    assert row["packages"]["declined"]["state"] == "blocked"
    assert row["packages"]["accepted"]["state"] == "completed"
    assert row["additional_cost_usd"] is None
    assert calls == ["qa", "qa", "security"]
    totals = report["totals"]
    assert totals["founder_interventions_reported"] == 1
    assert totals["completed"] == 1
    assert totals["review_cycles"] == 2
    assert totals["consultations_reserved"] == 3
    assert totals["reviewer_tokens"] == {"output_tokens": 6}
