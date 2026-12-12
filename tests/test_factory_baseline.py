import pytest

from factory.policy import Blocked
from factory.test_baseline import Evidence, compare, guards, policy_files, source_compare, suite, write
from factory.verification import Verification
from tests.test_factory import TICKET


@pytest.fixture
def sources(tmp_path):
    (tmp_path / "tests").mkdir()
    test = tmp_path / "tests" / "test_behavior.py"
    test.write_text("def test_kept():\n    assert 1 == 1\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    baseline = {"schema": 1, "guards": guards(tmp_path), "policy": policy_files(tmp_path)}
    return tmp_path, test, baseline


def test_additive_regression_is_allowed(sources):
    root, test, baseline = sources
    with test.open("a", encoding="utf-8") as file:
        file.write("\ndef test_added():\n    assert 2 == 2\n")
    assert not source_compare(baseline, root)


@pytest.mark.parametrize(
    "replacement", ["", "def test_kept():\n    pass\n", "def test_kept():\n    assert True\n"]
)
def test_removed_or_weakened_behavior_blocks(sources, replacement):
    root, test, baseline = sources
    test.write_text(replacement, encoding="utf-8")
    assert any("test_kept" in error for error in source_compare(baseline, root))


def test_new_discovery_override_blocks(sources):
    root, _, baseline = sources
    (root / "pytest.ini").write_text("[pytest]\naddopts = -k nothing\n", encoding="utf-8")
    assert source_compare(baseline, root) == ["Discovery or verification policy changed: pytest.ini"]


def test_verifier_stops_before_running_a_weakened_candidate(sources, monkeypatch):
    from unittest.mock import Mock

    root, test, baseline = sources
    policy = root / "baseline.json"
    write(policy, baseline)
    test.write_text("def test_kept():\n    pass\n", encoding="utf-8")
    process = Mock()
    monkeypatch.setattr("factory.verification.invoke", process)
    monkeypatch.setattr("factory.verification.shutil.which", lambda _: "uv.exe")
    verifier = Verification(Mock(), Mock(), policy)
    with pytest.raises(Blocked, match="Test regression baseline failed"):
        verifier.run(TICKET, root, lambda: 10)
    process.assert_not_called()


def test_outcome_and_coverage_reductions_are_detected():
    node = "tests/test_security.py::test_contract"
    baseline = {
        "schema": 1,
        "node_ids": [node],
        "results": {node: {"outcome": "passed"}},
        "coverage": {"aksharamd/security.py": {"percent_covered": 95}},
    }
    current = {
        "schema": 1,
        "node_ids": [node],
        "executed": True,
        "results": {node: {"outcome": "xfailed"}},
        "coverage": {"aksharamd/security.py": {"percent_covered": 90}},
    }
    assert len(compare(baseline, current, "cybersecurity")["regressions"]) == 2
    assert suite(node) == "cybersecurity"


def test_evidence_accumulates_duration_and_counts_xfail():
    from types import SimpleNamespace

    evidence = Evidence()
    common = {"nodeid": "tests/test_foo.py::test_one", "failed": False}
    evidence.pytest_runtest_logreport(SimpleNamespace(**common, duration=1, when="setup", skipped=False))
    evidence.pytest_runtest_logreport(
        SimpleNamespace(**common, duration=2, when="call", skipped=True, wasxfail="reason")
    )
    assert evidence.results[common["nodeid"]] == {"outcome": "xfailed", "seconds": 3}


def test_file_backed_review_input_handles_payloads_larger_than_a_pipe_buffer(tmp_path):
    import sys

    from factory.process import invoke

    control = tmp_path / "review"
    control.mkdir()
    payload = b"review evidence\n" * 2_000
    result = invoke(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
        control,
        data=payload,
        stage="review-input regression",
        file_input=True,
    )
    assert result.stdout == payload
    assert not list(control.iterdir())
