import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from factory.adapters import CI_GATES, GitHub
from factory.policy import Blocked, GovernanceMode, load_config
from factory.recovery import release_unpublished
from factory.state import Ledger
from factory.test_baseline import run_cli, source_fingerprint
from factory.verification import expected_cases, read_test_report
from tests.test_factory import TICKET

BASE = Path(__file__).resolve().parents[1]


def test_failed_publication_can_release_reservation_only_after_remote_absence(tmp_path):
    ledger = Ledger(tmp_path)
    github, repo = Mock(), Mock()
    github.existing.return_value = None
    repo.remote_task_head.return_value = "c" * 40
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "worktree", 2)
        for stage in ("building", "reviewing", "verifying"):
            ledger.transition(TICKET.number, stage)
        ledger.transition(TICKET.number, "publishing", head="a" * 40, pr_open=1)
        ledger.interrupt(TICKET.number, "push failed")
        with pytest.raises(Blocked, match="remote task branch"):
            release_unpublished(ledger, github, repo, TICKET.number)
        assert ledger.list()[0]["pr_open"]
        repo.remote_task_head.return_value = None
        release_unpublished(ledger, github, repo, TICKET.number)
        assert ledger.list()[0]["status"] == "interrupted"
        assert not ledger.list()[0]["pr_open"]
        assert not ledger.claim(TICKET, tmp_path / "retry", 2)
        assert ledger.events(TICKET.number)[-1]["stage"] == "unpublished_reservation_released"


def _mock_github(protection):
    git = GitHub.__new__(GitHub)
    git._request = lambda endpoint: (
        protection if endpoint.endswith("/protection") else
        {"name": endpoint.split("/")[1], "protected": True}
    )
    return git


def _team_protection():
    return {
        "required_pull_request_reviews": {
            "required_approving_review_count": 1, "dismiss_stale_reviews": True,
        },
        "required_status_checks": {
            "strict": True, "checks": [{"context": name, "app_id": 15368} for name in CI_GATES],
        },
        "enforce_admins": {"enabled": True},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
    }


def _solo_protection():
    return {
        "required_pull_request_reviews": {"required_approving_review_count": 0},
        "required_status_checks": {
            "strict": True, "checks": [{"context": name, "app_id": 15368} for name in CI_GATES],
        },
        "enforce_admins": {"enabled": True},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
    }


@pytest.mark.parametrize("weakening", ["reviews", "checks", "force", "delete", "admins", "bypass"])
def test_team_mode_protected_flag_is_insufficient(weakening):
    protection = _team_protection()
    git = _mock_github(protection)
    git.require_protected_branches(GovernanceMode.team)
    if weakening == "bypass":
        protection["required_pull_request_reviews"]["bypass_pull_request_allowances"] = {"teams": ["x"]}
    elif weakening == "checks":
        protection["required_status_checks"]["checks"][0]["app_id"] = None
    else:
        key, option, value = {
            "reviews": ("required_pull_request_reviews", "required_approving_review_count", 0),
            "force": ("allow_force_pushes", "enabled", True),
            "delete": ("allow_deletions", "enabled", True),
            "admins": ("enforce_admins", "enabled", False),
        }[weakening]
        protection[key][option] = value
    with pytest.raises(Blocked, match="bypass protections"):
        git.require_protected_branches(GovernanceMode.team)


def test_solo_maintainer_permits_zero_approvals():
    protection = _solo_protection()
    git = _mock_github(protection)
    git.require_protected_branches(GovernanceMode.solo_maintainer)


@pytest.mark.parametrize("weakening", ["checks", "force", "delete", "admins", "bypass"])
def test_solo_maintainer_blocks_non_approval_weakening(weakening):
    protection = _solo_protection()
    git = _mock_github(protection)
    git.require_protected_branches(GovernanceMode.solo_maintainer)
    if weakening == "bypass":
        protection["required_pull_request_reviews"]["bypass_pull_request_allowances"] = {"users": ["bot"]}
    elif weakening == "checks":
        protection["required_status_checks"]["checks"][0]["app_id"] = None
    else:
        key, option, value = {
            "force": ("allow_force_pushes", "enabled", True),
            "delete": ("allow_deletions", "enabled", True),
            "admins": ("enforce_admins", "enabled", False),
        }[weakening]
        protection[key][option] = value
    with pytest.raises(Blocked, match="bypass protections"):
        git.require_protected_branches(GovernanceMode.solo_maintainer)


def test_team_mode_blocks_zero_approvals():
    protection = _team_protection()
    protection["required_pull_request_reviews"]["required_approving_review_count"] = 0
    git = _mock_github(protection)
    with pytest.raises(Blocked, match="bypass protections"):
        git.require_protected_branches(GovernanceMode.team)


def test_team_mode_requires_stale_review_dismissal():
    protection = _team_protection()
    protection["required_pull_request_reviews"]["dismiss_stale_reviews"] = False
    git = _mock_github(protection)
    with pytest.raises(Blocked, match="bypass protections"):
        git.require_protected_branches(GovernanceMode.team)


def test_governance_mode_in_config_must_be_valid(tmp_path):
    config_path = BASE / "factory" / "config.toml"
    invalid = tmp_path / "config.toml"
    invalid.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'governance_mode = "solo_maintainer"',
            'governance_mode = "committee_review"',
        ),
        encoding="utf-8",
    )
    with pytest.raises(Blocked, match="governance_mode"):
        load_config(invalid)


def test_governance_mode_missing_from_config_is_rejected(tmp_path):
    config_path = BASE / "factory" / "config.toml"
    # Remove only the key=value line; leave comment lines intact so other
    # required fields are not accidentally stripped.
    lines = [
        line for line in config_path.read_text(encoding="utf-8").splitlines()
        if not line.startswith("governance_mode ")
    ]
    invalid = tmp_path / "config.toml"
    invalid.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(Blocked, match="governance_mode"):
        load_config(invalid)


@pytest.mark.parametrize("extra", ["", "<skipped/>", "<skipped type='pytest.xfail'/>", None])
def test_mandatory_report_requires_every_parameter_and_outcome(tmp_path, extra):
    source = "tests/test_behavior.py"
    expected = expected_cases(
        {"node_ids": [f"{source}::TestCase::test_one[{i}]" for i in range(2)]}, (source,)
    )
    report = tmp_path / "results.xml"
    one = "<testcase file='tests/test_behavior.py' classname='tests.test_behavior.TestCase' name='test_one"
    second = "" if extra is None else f"{one}[1]'>{extra}</testcase>"
    report.write_text(f"<testsuite>{one}[0]' />{second}</testsuite>", encoding="utf-8")
    if extra == "":
        assert read_test_report(report, (source,), expected)["passed"] == 2
    else:
        with pytest.raises(Blocked, match="mandatory"):
            read_test_report(report, (source,), expected)


def test_dirty_non_python_fixture_invalidates_source_fingerprint(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    fixture = tmp_path / "tests" / "fixture.json"
    fixture.parent.mkdir()
    fixture.write_text('{"field": 1}', encoding="utf-8")
    evidence = {"policy": {}, "guards": {}}
    before = source_fingerprint(tmp_path, evidence)
    fixture.write_text('{"field": 2}', encoding="utf-8")
    assert source_fingerprint(tmp_path, evidence) != before


@pytest.mark.parametrize("hardlink", [False, True])
def test_coverage_cannot_alias_trusted_baseline(tmp_path, hardlink):
    baseline = tmp_path / "factory" / "test-baseline.json"
    baseline.parent.mkdir()
    baseline.write_text("trusted", encoding="utf-8")
    output = tmp_path / "inventory.json"
    alias = tmp_path / "coverage.json"
    if hardlink:
        os.link(baseline, alias)
    with pytest.raises(Blocked, match="aliases"):
        run_cli(SimpleNamespace(test_action="inventory", output=output, coverage=alias if hardlink else baseline,
                                run=True), tmp_path)
    assert baseline.read_text(encoding="utf-8") == "trusted"


def test_concurrent_file_input_preserves_empty_control_directory(tmp_path):
    from factory.process import invoke

    cwd = tmp_path / "hooks"
    cwd.mkdir()
    barrier = threading.Barrier(2)

    def reviewer(payload):
        barrier.wait(timeout=5)
        command = (
            "import pathlib,sys,time; time.sleep(.15); "
            "assert not list(pathlib.Path.cwd().iterdir()); "
            "sys.stdout.buffer.write(sys.stdin.buffer.read())"
        )
        result = invoke([sys.executable, "-c", command], cwd, stage="review canary",
                        data=payload, file_input=True, timeout=10)
        return result.stdout

    prompts = [b"a" * 65536, b"b" * 65536]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(reviewer, prompts)) == prompts
    assert not list(cwd.iterdir())
