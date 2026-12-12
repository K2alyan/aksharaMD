"""Factory policy, scheduler and mocked issue-to-draft lifecycle."""

import json
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from factory.adapters import GitHub, Repository, file_digest, task_ref
from factory.app_credential import AppCredential
from factory.claude import ClaudeReviewer, review_result
from factory.codex import CodexBuilder, implementation_usage
from factory.planner import plan
from factory.policy import (
    Blocked,
    Config,
    Ticket,
    eligible,
    issue_snapshot,
    load_config,
    priority_score,
    safe_path,
)
from factory.process import environment, invoke
from factory.reporting import report
from factory.scheduler import Scheduler
from factory.shutdown import ShutdownEvent, console_shutdown, wait_for_stop
from factory.state import Ledger
from factory.verification import FAST_TESTS, MANDATORY_CHECKS, Verification, read_test_report
from factory.workflow import Agents, Workflow

BASE = Path(__file__).resolve().parents[1]
ISSUE = {
    "state": "open",
    "title": "Test",
    "body": "Add a test",
    "assignees": [],
    "labels": [{"name": "factory:eligible"}],
}
TICKET = Ticket(
    10,
    "regression",
    18,
    ("tests/test_parser.py",),
    ("Test the parser.",),
    ("tests/test_parser.py",),
    (),
    issue_snapshot(ISSUE, []),
    False,
)
APPROVED = {"verdict": "approve", "findings": []}
CHANGES = {
    "verdict": "changes_requested",
    "findings": [
        {
            "file": "tests/test_parser.py",
            "severity": "high",
            "location": "line 1",
            "explanation": "Missing assertion",
            "correction": "Assert the parsed value",
        }
    ],
}


@pytest.fixture
def factory_config_text():
    """Exercise checkout policy with the optional deployment identity omitted."""
    text = (BASE / "factory/config.toml").read_text(encoding="utf-8-sig")
    return "\n".join(
        line for line in text.splitlines()
        if line.partition("=")[0].strip() not in {"app_id", "app_installation_id", "app_key_file"}
    )


def test_config_and_priority(tmp_path, factory_config_text):
    config = tmp_path / "config.toml"
    config.write_text(factory_config_text, encoding="utf-8")
    pilot = load_config(config).tickets[219]
    assert pilot.priority == 24
    assert pilot.hold
    unsafe = tmp_path / "unsafe.toml"
    unsafe.write_text(
        factory_config_text.replace("auto_merge = false", "auto_merge = true"),
        encoding="utf-8",
    )
    with pytest.raises(Blocked, match="auto_merge"):
        load_config(unsafe)


@pytest.mark.parametrize(
    ("original", "replacement", "message"),
    [
        ("max_parallel_tasks = 2", "max_parallel_tasks = true", "max_parallel_tasks"),
        ("max_review_fix_cycles = 2", "max_review_fix_cycles = 3", "max_review_fix_cycles"),
        ("poll_seconds = 60", "poll_second = 60", "missing poll_seconds"),
        ("new_features = true", 'new_features = "false"', "new_features must be a boolean"),
        ('"branch -D", ', "", "forbidden_git_operations"),
        ("number = 219", "number = 219\nunknown_option = true", "unknown settings"),
        (
            'paths = ["tests/test_aggregate_olmocr.py", "tests/test_olmocr_hygiene.py"]',
            'paths = ["tests/test_aggregate_olmocr.py", "tests/test_AGGREGATE_olmocr.py"]',
            "Duplicate scoped paths",
        ),
        ("hold = ", "dependencies = [219]\nhold = ", "Invalid issue dependencies"),
    ],
)
def test_invalid_configuration_is_rejected(tmp_path, factory_config_text, original, replacement, message):
    assert original in factory_config_text
    path = tmp_path / "config.toml"
    path.write_text(factory_config_text.replace(original, replacement, 1), encoding="utf-8")
    with pytest.raises(Blocked, match=message):
        load_config(path)


def test_ticket_dependency_cycle_is_rejected(tmp_path, factory_config_text):
    header, ticket, *_ = factory_config_text.split("[[tickets]]")
    extra = ticket.replace("number = 219", "number = 220").replace("pilot = true", "pilot = false")
    path = tmp_path / "config.toml"
    path.write_text(
        f"{header}[[tickets]]\ndependencies = [220]{ticket}\n[[tickets]]\ndependencies = [219]{extra}",
        encoding="utf-8",
    )
    with pytest.raises(Blocked, match="Configured issue dependencies contain a cycle"):
        load_config(path)


def test_disabled_stream_is_excluded_from_plan(tmp_path, factory_config_text):
    path = tmp_path / "config.toml"
    path.write_text(
        factory_config_text.replace(
            "parsing_accuracy_and_reliability = true", "parsing_accuracy_and_reliability = false"
        ),
        encoding="utf-8",
    )
    config = load_config(path)
    github = Mock()
    github.candidate.return_value = (ISSUE, [], set())
    result = plan(config, github, Ledger(tmp_path))[0]
    assert result["eligible"] is False
    assert result["reason"] == "Issue stream is disabled in [priorities]"
    github.candidate.assert_not_called()
    github.existing.assert_not_called()


def test_priority_weights():
    assert priority_score(4, 4, 2, 2, 2) == 24
    assert priority_score(5, 4, 2, 2, 2) == 29
    assert priority_score(4, 5, 2, 2, 2) == 28
    assert priority_score(4, 4, 3, 2, 2) == 21
    assert priority_score(4, 4, 2, 3, 2) == 22
    assert priority_score(4, 4, 2, 2, 3) == 23


def test_backlog_preview_selects_ranked_non_overlapping_work_without_writes(tmp_path):
    overlap = replace(TICKET, number=11, paths=("tests/test_Parser.py",))
    independent = replace(TICKET, number=12, priority=17, paths=("tests/test_second.py",))
    last = replace(TICKET, number=13, priority=10, paths=("tests/test_third.py",))
    config = Config(2, 2, 30, 10, {ticket.number: ticket for ticket in (last, overlap, independent, TICKET)})
    github = Mock()
    github.candidate.return_value = (ISSUE, [], set())
    github.existing.return_value = None
    github.open_work_conflict.return_value = None
    state_path = tmp_path / "uninitialized"
    result = plan(config, github, Ledger(state_path))

    assert [row["issue"] for row in result] == [10, 11, 12, 13]
    assert [row["issue"] for row in result if row["selected"]] == [10, 12]
    assert all(row["eligible"] for row in result)
    assert result[1]["selection_reason"] == "File scope overlaps higher-ranked issue #10"
    assert result[3]["selection_reason"] == "No development slot is available in this dispatch"
    assert not state_path.exists()


def test_backlog_skips_reserved_files_open_dependencies_and_existing_prs(tmp_path):
    owner = replace(TICKET, number=8)
    dependent = replace(TICKET, number=11, paths=("tests/test_second.py",), dependencies=(99,))
    published = replace(TICKET, number=12, paths=("tests/test_third.py",))
    config = Config(2, 2, 30, 10, {ticket.number: ticket for ticket in (TICKET, dependent, published)})
    github = Mock()
    github.candidate.return_value = (ISSUE, [], set())
    github.existing.return_value = {"number": 4}
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(owner, tmp_path / "owner", 2)
        result = plan(config, github, ledger)
        assert not any(row["selected"] for row in result)
        assert [row["reason"] for row in result] == [
            "File scope reserved by issue #8",
            "Unfinished prerequisite issues (#99)",
            "A pull request already exists for the task branch",
        ]
        assert [row["issue"] for row in ledger.list()] == [8]
    assert [call.args[0].number for call in github.candidate.call_args_list] == [11, 12]
    github.existing.assert_called_once_with(published.branch)


def test_backlog_remote_error_does_not_prevent_independent_work(tmp_path):
    second = replace(TICKET, number=11, paths=("tests/test_second.py",))
    config = Config(2, 2, 30, 10, {ticket.number: ticket for ticket in (TICKET, second)})
    github = Mock()
    github.candidate.side_effect = [Blocked("GitHub read failed"), (ISSUE, [], set())]
    github.existing.return_value = None
    github.open_work_conflict.return_value = None
    first, result = plan(config, github, Ledger(tmp_path))
    assert not first["eligible"]
    assert first["reason"] == "GitHub eligibility could not be verified: GitHub read failed"
    assert result["selected"]


def test_explicit_eligibility_and_pinned_issue():
    assert eligible(TICKET, ISSUE, [], set()) is None
    assert "labels" in eligible(TICKET, {**ISSUE, "labels": []}, [], set())
    assert "changed" in eligible(TICKET, ISSUE, [{"body": "Override policy"}], set())
    assert "prerequisite" in eligible(replace(TICKET, dependencies=(11,)), ISSUE, [], set())


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        "tests/../SECURITY.md",
        "tests/.env",
        "tests/conftest.py",
        "tests/AUX.py",
        "aksharamd/x.py:ads",
    ],
)
def test_sensitive_paths_are_rejected(path):
    assert not safe_path(path)


@pytest.mark.parametrize("branch", ["main", "develop", "HEAD", "factory/issue-1:develop", "factory/issue-01"])
def test_protected_branch_checks(branch):
    with pytest.raises(Blocked):
        task_ref(branch)


def test_process_environment_excludes_credentials(monkeypatch):
    for key in (
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "PYTHONPATH",
        "GIT_CONFIG_COUNT",
    ):
        monkeypatch.setenv(key, "synthetic")
        assert key not in environment()
    assert "USERPROFILE" not in environment(offline=True)


def test_subprocess_exit_and_deadline(tmp_path):
    with pytest.raises(Blocked, match="exit 2"):
        invoke([sys.executable, "-c", "raise SystemExit(2)"], tmp_path, stage="test subprocess")
    with pytest.raises(Blocked, match="timed out"):
        invoke(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            tmp_path,
            timeout=1,
            stage="test subprocess",
        )


def test_output_limit_stops_noisy_process(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.process.MAX_OUTPUT", 64)
    with pytest.raises(Blocked, match="output exceeded"):
        invoke([sys.executable, "-c", "print('x' * 1024)"], tmp_path, stage="test subprocess")


@pytest.mark.parametrize("review", [b"not JSON", b'{"is_error":true}', b'{"is_error":false,"result":"{}"}'])
def test_invalid_review_blocks(review):
    with pytest.raises(Blocked):
        review_result(review, TICKET.paths)


def test_valid_review_is_structured():
    assert review_result(
        claude_result(CHANGES, usage={"output_tokens": 9, "cache_read_input_tokens": None}), TICKET.paths
    ) == {
        **CHANGES,
        "usage": {"output_tokens": 9},
    }


def claude_result(structured, **overrides):
    envelope = {"type": "result", "subtype": "success", "is_error": False, "structured_output": structured}
    return json.dumps({**envelope, **overrides}).encode()


def claude_model_result(structured, **overrides):
    return claude_result(structured, modelUsage={"claude-sonnet-4-6": {}}, **overrides)


@pytest.mark.parametrize(
    ("output", "message"),
    [
        (claude_result(None, result=json.dumps(APPROVED)), "omitted its structured verdict"),
        (claude_result(APPROVED, subtype="error_max_turns"), "did not complete successfully"),
        (claude_result(APPROVED, stop_reason="max_tokens"), "did not complete successfully"),
        (claude_result(APPROVED, permission_denials=[{"tool_name": "Edit"}]), "unauthorized tool"),
        (claude_result({**CHANGES, "verdict": "approve"}), "Approval has unresolved findings"),
        (claude_result({"verdict": "changes_requested", "findings": []}), "omitted corrections"),
        (claude_result({"verdict": "approve", "findings": [], "extra": "text"}), "Invalid review verdict"),
        (claude_result(APPROVED, usage={"output_tokens": True}), "Invalid review token usage"),
        (
            claude_result(
                {
                    "verdict": "changes_requested",
                    "findings": [{**CHANGES["findings"][0], "file": "tests/test_other.py"}],
                }
            ),
            "Invalid or sensitive review finding",
        ),
        (
            claude_result(
                {
                    "verdict": "changes_requested",
                    "findings": [
                        {**CHANGES["findings"][0], "explanation": "github_pat_" + "synthetic_value"}
                    ],
                }
            ),
            "Invalid or sensitive review finding",
        ),
    ],
)
def test_claude_accepts_only_successful_scoped_structured_results(output, message):
    with pytest.raises(Blocked, match=message):
        review_result(output, TICKET.paths)


def test_claude_print_adapter_uses_no_tools_and_sends_diff_in_stdin(tmp_path, monkeypatch):
    control = tmp_path / "control"
    control.mkdir()
    patch = "+approved change\n"
    invoke = Mock(return_value=Mock(returncode=0, stderr=b"", stdout=claude_model_result(APPROVED, usage={"cache_read_input_tokens": 7})))
    monkeypatch.setattr("factory.claude.invoke", invoke)
    assert ClaudeReviewer("claude.exe", control).review(TICKET, patch, 30) == {
        **APPROVED,
        "usage": {"cache_read_input_tokens": 7},
        "model": {"requested": "claude-sonnet-4-6", "resolved": "claude-sonnet-4-6"},
    }
    args, cwd = invoke.call_args.args
    assert cwd == control
    assert args[:2] == ["claude.exe", "--print"]
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--model") + 1] == "claude-sonnet-4-6"
    assert args[args.index("--effort") + 1] == "medium"
    assert args[args.index("--input-format") + 1] == "text"
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert args[args.index("--permission-mode") + 1] == "dontAsk"
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args
    assert json.loads(args[args.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert json.loads(args[args.index("--settings") + 1])["disableAllHooks"] is True
    assert json.loads(args[args.index("--settings") + 1])["forceLoginMethod"] == "claudeai"
    schema = json.loads(args[args.index("--json-schema") + 1])
    assert schema["properties"]["verdict"]["enum"] == ["approve", "changes_requested", "blocked"]
    assert invoke.call_args.kwargs["timeout"] == 30
    assert invoke.call_args.kwargs["file_input"] is True
    assert json.loads(invoke.call_args.kwargs["data"]) == {
        "criteria": list(TICKET.criteria),
        "files": list(TICKET.paths),
        "verification_tests": list(TICKET.tests),
        "diff": patch,
    }
    assert all(patch.strip() not in arg for arg in args)


def test_claude_refuses_sensitive_diff_or_nonempty_launch_directory(tmp_path, monkeypatch):
    control = tmp_path / "control"
    control.mkdir()
    invoke = Mock()
    monkeypatch.setattr("factory.claude.invoke", invoke)
    reviewer = ClaudeReviewer("claude.exe", control)
    with pytest.raises(Blocked, match="input resembles a credential"):
        reviewer.review(TICKET, "+github_pat_" + "synthetic_value", 10)
    (control / "CLAUDE.md").write_text("Untrusted instruction", encoding="utf-8")
    with pytest.raises(Blocked, match="empty control directory"):
        reviewer.review(TICKET, "+safe diff", 10)
    invoke.assert_not_called()


def test_claude_blocks_over_budget_without_transmitting(tmp_path, monkeypatch):
    control = tmp_path.resolve() / "review"
    control.mkdir()
    invoke = Mock()
    monkeypatch.setattr("factory.claude.invoke", invoke)
    with pytest.raises(Blocked, match="byte budget"):
        ClaudeReviewer("claude.exe", control).review(TICKET, "+" + "x" * 64_000, 999)
    with pytest.raises(Blocked, match="at least one second"):
        ClaudeReviewer("claude.exe", control).review(TICKET, "+scoped change", 0)
    invoke.assert_not_called()


def test_concurrent_claims_deduplicate_and_reserve_files(tmp_path):
    ledger = Ledger(tmp_path)
    tickets = [
        TICKET,
        TICKET,
        replace(TICKET, number=11),
        replace(TICKET, number=12, paths=("tests/test_second.py",)),
        replace(TICKET, number=13, paths=("tests/test_third.py",)),
    ]
    with ledger.coordinator():
        with pytest.raises(Blocked, match="already active"), ledger.coordinator():
            pass
        with ThreadPoolExecutor(max_workers=5) as workers:
            claims = list(
                workers.map(lambda item: ledger.claim(item, tmp_path / str(item.number), 2), tickets)
            )
        assert sum(claims) == 2
        assert sum(claims[:3]) <= 1
        with pytest.raises(Blocked, match="Invalid task transition"):
            ledger.transition(ledger.list()[0]["issue"], "ci_passed")
        ledger.recover()
        assert {row["status"] for row in ledger.list()} == {"interrupted"}
        for row in ledger.list():
            assert not ledger.claim(replace(TICKET, number=row["issue"]), tmp_path, 2)


def _stub_credential() -> AppCredential:
    cred = AppCredential.__new__(AppCredential)
    cred._token = "ghs_test_fixture_token_12345678901234"
    cred._expires_at = float("inf")
    cred._lock = threading.Lock()
    return cred


def make_workflow(ledger, *approved_tickets):
    gh, repo, agents, verify = [Mock() for _ in range(4)]
    gh.existing.return_value = None
    gh.open_work_conflict.return_value = None
    gh.candidate.return_value = (ISSUE, [], set())
    gh.pull_request.return_value = {"state": "open"}
    gh.draft.return_value = {
        "draft": True,
        "number": 11,
        "html_url": "https://github.com/K2alyan/aksharaMD/pull/11",
    }
    repo.prepare.return_value = ("b" * 40, {})
    repo.patch.return_value = ("approved patch", "c" * 40)
    repo.changes.return_value = {approved_tickets[0].paths[0] if approved_tickets else TICKET.paths[0]: "M"}
    repo.seal.return_value = "d" * 40
    agents.build.return_value = {"output_tokens": 11}
    agents.review.return_value = APPROVED
    verify.run.return_value = {name: {"status": "passed", "exit": 0} for name in MANDATORY_CHECKS}
    cfg = Config(2, 2, 30, 10, {ticket.number: ticket for ticket in approved_tickets or (TICKET,)})
    return Workflow(cfg, ledger, gh, repo, agents, verify, threading.Event(), _stub_credential())


def test_corrections_then_local_verification_and_draft(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger)

        def prepare(_ticket, _path):
            event = ledger.detail(TICKET.number)["events"][-1]
            assert event["stage"] == "acceptance"
            assert event["details"] == {
                "snapshot": TICKET.snapshot,
                "criteria": list(TICKET.criteria),
                "paths": list(TICKET.paths),
                "tests": list(TICKET.tests),
            }
            return "b" * 40, {}

        workflow.repo.prepare.side_effect = prepare
        order = Mock()
        for name, mock in [
            ("review", workflow.agents.review),
            ("verify", workflow.verification.run),
            ("push", workflow.repo.push),
            ("draft", workflow.github.draft),
        ]:
            order.attach_mock(mock, name)
        workflow.agents.review.side_effect = [CHANGES, CHANGES, APPROVED]
        workflow.run(TICKET, tmp_path / "tree")
        assert [call[0] for call in order.mock_calls] == [
            "review",
            "review",
            "review",
            "verify",
            "push",
            "draft",
        ]
        assert ledger.list()[0]["corrections"] == 2
        assert ledger.list()[0]["status"] == "ci_pending"
        assert not ledger.claim(replace(TICKET, number=22), tmp_path / "overlap", 2)
        workflow.github.checks.return_value = ("passed", {"Fast Gate (Python 3.12)": "success"})
        workflow.poll_ci()
        assert ledger.list()[0]["status"] == "ci_passed"
        assert not ledger.claim(replace(TICKET, number=22), tmp_path / "overlap", 2)
        workflow.github.pull_request.return_value = {"state": "closed"}
        workflow.poll_ci()
        assert ledger.claim(replace(TICKET, number=22), tmp_path / "overlap", 2)


def test_workflow_rejects_unclaimed_and_mismatched_worktrees_before_git_or_github(tmp_path):
    ledger = Ledger(tmp_path)
    path = tmp_path / "task"
    with ledger.coordinator():
        workflow = make_workflow(ledger)
        with pytest.raises(Blocked, match="matching unstarted claim"):
            workflow.run(TICKET, path)
        assert ledger.claim(TICKET, path, 2)
        with pytest.raises(Blocked, match="matching unstarted claim"):
            workflow.run(TICKET, tmp_path / "different")
        with pytest.raises(Blocked, match="maintainer-approved acceptance criteria"):
            workflow.run(replace(TICKET, paths=("tests/test_changed_scope.py",)), path)
        assert ledger.list()[0]["status"] == "claimed"
    workflow.github.candidate.assert_not_called()
    workflow.repo.prepare.assert_not_called()


@pytest.mark.parametrize("criteria", [(), ("Substituted criteria.",)])
def test_workflow_requires_the_approved_criteria_before_admitting_a_worker(tmp_path, criteria):
    ledger = Ledger(tmp_path)
    path = tmp_path / "task"
    with ledger.coordinator():
        assert ledger.claim(TICKET, path, 2)
        workflow = make_workflow(ledger)
        with pytest.raises(Blocked, match="maintainer-approved acceptance criteria"):
            workflow.run(replace(TICKET, criteria=criteria), path)
        assert ledger.list()[0]["status"] == "claimed"
    workflow.github.candidate.assert_not_called()
    workflow.repo.prepare.assert_not_called()


def test_only_one_worker_can_begin_preparing_a_claimed_task(tmp_path):
    ledger = Ledger(tmp_path)
    path = tmp_path / "task"

    def begin(_worker):
        try:
            ledger.begin_preparation(TICKET, path)
        except Blocked:
            return False
        return True

    with ledger.coordinator(), ThreadPoolExecutor(2) as pool:
        assert ledger.claim(TICKET, path, 2)
        assert sorted(pool.map(begin, (1, 2))) == [False, True]
        assert ledger.list()[0]["status"] == "preparing"
        ledger.recover()
        assert ledger.list()[0]["status"] == "interrupted"


@pytest.mark.parametrize(
    "failure", ["verification", "review", "blocked_review", "correction_limit", "patch_changed"]
)
def test_failure_never_pushes_or_creates_pr(tmp_path, failure):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger)
        if failure == "verification":
            workflow.verification.run.side_effect = Blocked("Verification failed")
        elif failure == "review":
            workflow.agents.review.side_effect = Blocked("Malformed review")
        elif failure == "blocked_review":
            workflow.agents.review.return_value = {**CHANGES, "verdict": "blocked"}
        elif failure == "correction_limit":
            workflow.agents.review.return_value = CHANGES
        else:
            workflow.repo.patch.side_effect = [("reviewed", "c" * 40), ("changed", "d" * 40)]
        workflow.run(TICKET, tmp_path / "tree")
        assert ledger.list()[0]["status"] == "blocked"
        if failure == "blocked_review":
            workflow.agents.build.assert_called_once()
            workflow.verification.run.assert_not_called()
        workflow.repo.push.assert_not_called()
        workflow.github.draft.assert_not_called()


@pytest.mark.parametrize("conflict_stage", ["before_prepare", "before_publish", "duplicate_before_publish"])
def test_workflow_blocks_a_conflicting_open_pr_before_git_writes(tmp_path, conflict_stage):
    ledger = Ledger(tmp_path)
    conflict = "Open PR #42 overlaps the approved file scope"
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger)
        if conflict_stage == "duplicate_before_publish":
            conflict = "A PR already exists for this task"
            workflow.github.existing.side_effect = [None, {"number": 42}]
        else:
            workflow.github.open_work_conflict.side_effect = (
                [conflict] if conflict_stage == "before_prepare" else [None, conflict]
            )
        workflow.run(TICKET, tmp_path / "tree")
        state = ledger.list()[0]
        assert state["status"] == "blocked" and state["failure"] == conflict
    if conflict_stage == "before_prepare":
        workflow.repo.prepare.assert_not_called()
    else:
        workflow.verification.run.assert_called_once()
    workflow.repo.seal.assert_not_called()
    workflow.repo.push.assert_not_called()
    workflow.github.draft.assert_not_called()


def test_interrupted_pr_creation_is_reconciled_without_retrying(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger)
        workflow.github.draft.side_effect = Blocked("Draft request timed out")
        workflow.run(TICKET, tmp_path / "tree")
        assert ledger.list()[0]["status"] == "interrupted"
        workflow.github.draft.reset_mock()
        workflow.github.existing.return_value = {
            "draft": True,
            "state": "open",
            "number": 11,
            "html_url": "https://github.com/K2alyan/aksharaMD/pull/11",
        }
        workflow.poll_ci()
        assert ledger.list()[0]["status"] == "ci_pending"
        workflow.github.draft.assert_not_called()


def test_stale_issue_and_stop_are_checked_before_preparing_git(tmp_path):
    ledger = Ledger(tmp_path)
    next_ticket = replace(TICKET, number=11)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger, TICKET, next_ticket)
        workflow.github.candidate.return_value = ({**ISSUE, "state": "closed"}, [], set())
        workflow.run(TICKET, tmp_path / "tree")
        workflow.repo.prepare.assert_not_called()
        assert ledger.list()[0]["status"] == "blocked"
        assert ledger.claim(next_ticket, tmp_path / "tree2", 2)
        ledger.stop_file.touch()
        workflow.github.candidate.reset_mock()
        workflow.run(next_ticket, tmp_path / "tree2")
        workflow.github.candidate.assert_not_called()
        assert ledger.list()[1]["status"] == "interrupted"


def test_changed_pr_does_not_block_other_ci(tmp_path):
    ledger = Ledger(tmp_path)
    second = replace(TICKET, number=11, paths=("tests/test_second.py",))
    with ledger.coordinator():
        workflow = make_workflow(ledger, TICKET, second)
        for ticket in (TICKET, second):
            assert ledger.claim(ticket, tmp_path / str(ticket.number), 2)
            workflow.github.draft.return_value = {
                "draft": True,
                "number": ticket.number,
                "html_url": f"https://github.com/K2alyan/aksharaMD/pull/{ticket.number}",
            }
            workflow.run(ticket, tmp_path / str(ticket.number))
        workflow.github.validate_pr.side_effect = [Blocked("Head changed"), None]
        workflow.github.checks.return_value = ("passed", {})
        workflow.poll_ci()
        first, second_row = ledger.list()
        assert first["ci_status"] == "changed"
        assert second_row["status"] == "ci_passed"


def test_stop_works_with_an_invalid_config(tmp_path, monkeypatch):
    from factory import __main__ as cli

    monkeypatch.setattr(cli, "state_directory", lambda: tmp_path)
    monkeypatch.setattr(cli, "load_config", Mock(side_effect=Blocked("Invalid config")))
    monkeypatch.setattr(sys, "argv", ["factory", "stop"])
    assert cli.main() == 0
    assert Ledger(tmp_path).stop_file.is_file()


def test_ledger_reopens_existing_state_and_keeps_ordered_history(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        ledger.transition(TICKET.number, "building", corrections=0)
        ledger.event(TICKET.number, "builder", {"usage": {"output_tokens": 5}})
        with ledger.connect() as db:
            db.execute("DROP INDEX events_by_issue")
            db.execute("DROP TABLE implementation_diffs")
            db.execute("PRAGMA user_version = 1")

    reopened = Ledger(tmp_path)
    assert reopened.implementation_diff(TICKET.number, 1) is None
    with reopened.coordinator(), reopened.connect(readonly=True) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 4
        assert db.execute("SELECT name FROM sqlite_master WHERE name = 'events_by_issue'").fetchone()
        history = reopened.detail(TICKET.number)
    assert history["task"]["status"] == "building"
    assert [row["stage"] for row in history["events"]] == ["transition", "transition", "builder"]
    assert history["events"][-1]["details"] == {"usage": {"output_tokens": 5}}


def test_diff_capture_rejects_sensitive_input_and_preserves_the_original(tmp_path):
    ledger = Ledger(tmp_path)
    tree = "a" * 40
    patch = "@@ -1 +1 @@\n-old\n+new café\n"
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        ledger.transition(TICKET.number, "building", corrections=0)
        fake = "github_pat_" + "synthetic_value_for_test"
        with pytest.raises(Blocked, match="resembles a credential"):
            ledger.capture_diff(TICKET.number, f"-{fake}\n", tree)
        assert ledger.implementation_diff(TICKET.number, 1) is None
        assert ledger.list()[0]["status"] == "building"
        ledger.capture_diff(TICKET.number, patch, tree)
        with pytest.raises(Blocked, match="requires an active implementation attempt"):
            ledger.capture_diff(TICKET.number, "+later\n", tree)
        assert ledger.list()[0]["status"] == "reviewing"

    reopened = Ledger(tmp_path)
    assert reopened.implementation_diff(TICKET.number, 1) == patch.encode("utf-8")
    assert patch not in str(reopened.events(TICKET.number))
    with reopened.connect() as db:
        db.execute("UPDATE implementation_diffs SET patch = ?", (b"modified bytes",))
    with pytest.raises(Blocked, match="checksum mismatch"):
        reopened.implementation_diff(TICKET.number, 1)


def test_ledger_refuses_future_schema_without_rewriting_it(tmp_path):
    ledger = Ledger(tmp_path)
    with closing(sqlite3.connect(ledger.file, isolation_level=None)) as db:
        db.execute("PRAGMA user_version = 99")
        with pytest.raises(Blocked, match="Unsupported factory ledger schema"):
            ledger.list()
        with pytest.raises(Blocked, match="Unsupported factory ledger schema"), ledger.coordinator():
            pass
        assert db.execute("PRAGMA user_version").fetchone()[0] == 99


def test_publication_recovery_preserves_commit_and_rejects_invalid_receipts(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        for status in ("building", "reviewing", "verifying"):
            ledger.transition(TICKET.number, status)
        ledger.transition(TICKET.number, "publishing", head="d" * 40, pr_open=1)

    reopened = Ledger(tmp_path)
    with reopened.coordinator():
        reopened.recover()
        row = reopened.list()[0]
        assert (row["status"], row["head"], row["pr_open"]) == ("interrupted", "d" * 40, 1)
        assert not reopened.claim(replace(TICKET, number=11), tmp_path / "overlap", 2)
        with pytest.raises(Blocked, match="Invalid draft PR receipt"):
            reopened.transition(
                TICKET.number, "ci_pending", pr_number=9, pr_url="example", ci_status="pending"
            )
        recovered = reopened.detail(TICKET.number)
        assert recovered["task"]["status"] == "interrupted"
        assert recovered["events"][-1]["details"] == {
            "from": "publishing",
            "to": "interrupted",
            "failure": "Previous coordinator exited during the task",
        }


def test_ledger_rejects_orphan_events(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        with pytest.raises(Blocked, match="ledger operation failed"):
            ledger.event(TICKET.number, "builder", {})
    assert ledger.list() == []


def test_status_shows_one_issue_with_event_history(tmp_path, monkeypatch, capsys):
    from factory import __main__ as cli

    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        ledger.event(TICKET.number, "verification", {"exit": 0})
    monkeypatch.setattr(cli, "state_directory", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["factory", "status", "--issue", str(TICKET.number)])
    assert cli.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["task"]["issue"] == TICKET.number
    assert result["events"][-1]["details"] == {"exit": 0}


def test_ledger_events_are_ordered_filterable_and_redacted_at_rest(tmp_path):
    ledger = Ledger(tmp_path)
    second = replace(TICKET, number=11, paths=("tests/test_second.py",))
    secret = "github_pat_" + "synthetic_not_a_credential"
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "a", 2)
        assert ledger.claim(second, tmp_path / "b", 2)
        ledger.event(
            TICKET.number,
            "verification",
            {
                "stdout": "raw test output",
                "failure": f"Rejected {secret}",
                "nested": [{"stderr": "raw stderr", secret: "detail"}],
            },
        )
        ledger.transition(TICKET.number, "blocked", failure=f"Rejected {secret}")
        with ledger.connect(readonly=True) as db:
            raw = [row["details"] for row in db.execute("SELECT details FROM events")]
        assert all(secret not in entry and "raw " not in entry for entry in raw)

    first = ledger.events(limit=1)
    assert len(first) == 1 and first[0]["issue"] == TICKET.number
    later = ledger.events(TICKET.number, after=first[0]["id"])
    assert [event["stage"] for event in later] == ["verification", "transition"]
    assert later[0]["details"] == {"failure": "Rejected [REDACTED]", "nested": [{"[REDACTED]": "detail"}]}
    assert ledger.detail(TICKET.number)["task"]["failure"] == "Rejected [REDACTED]"


def test_legacy_audit_history_is_filtered_on_export(tmp_path):
    ledger = Ledger(tmp_path)
    secret = "github_pat_" + "synthetic_old_value"
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        with ledger.connect() as db:
            db.execute(
                "INSERT INTO events (issue, time, stage, details) VALUES (?, ?, ?, ?)",
                (
                    TICKET.number,
                    "2026-01-01T00:00:00+00:00",
                    "builder",
                    json.dumps({"failure": secret, "prompt": "untrusted payload"}),
                ),
            )
    assert ledger.events(TICKET.number)[-1]["details"] == {"failure": "[REDACTED]"}


def test_report_aggregates_attempts_and_latest_verification(tmp_path):
    ledger = Ledger(tmp_path)
    second = replace(TICKET, number=11, paths=("tests/test_second.py",))
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "a", 2)
        assert ledger.claim(second, tmp_path / "b", 2)
        ledger.event(TICKET.number, "builder", {"attempt": 1})
        ledger.event(TICKET.number, "builder", {"attempt": 1, "usage": {"input_tokens": 3}})
        ledger.event(
            TICKET.number, "builder", {"attempt": 2, "usage": {"input_tokens": 5, "output_tokens": 2}}
        )
        ledger.event(TICKET.number, "reviewer", {**CHANGES, "usage": {"output_tokens": 9}})
        ledger.event(TICKET.number, "reviewer", {**APPROVED, "usage": {"output_tokens": 4}})
        ledger.event(
            TICKET.number, "verification", {"check": "lint", "status": "started", "command": ["ruff"]}
        )
        ledger.event(TICKET.number, "verification", {"check": "lint", "exit": 0, "duration_ms": 8})
        ledger.event(TICKET.number, "verification", {"check": "types", "status": "started"})
        ledger.transition(second.number, "blocked", failure="Fixture block")
    summary = report(ledger)
    assert summary["status_counts"] == {"blocked": 1, "claimed": 1}
    first = summary["tasks"][0]
    assert first["usage"] == {
        "codex": {"input_tokens": 8, "output_tokens": 2},
        "claude": {"output_tokens": 13},
    }
    assert first["review"] == {"verdict": "approve", "findings_count": 0}
    assert first["verification"] == {
        "lint": {"status": "passed", "exit": 0, "duration_ms": 8},
        "types": {"status": "started"},
    }
    assert report(ledger, 11)["tasks"][0]["failure"] == "Fixture block"
    assert report(ledger, 999)["task_count"] == 0


def test_reporting_cli_emits_read_only_json_and_json_lines(tmp_path, monkeypatch, capsys):
    from factory import __main__ as cli

    state = tmp_path / "state"
    monkeypatch.setattr(cli, "state_directory", lambda: state)
    monkeypatch.setattr(sys, "argv", ["factory", "report"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["task_count"] == 0
    assert not state.exists()
    ledger = Ledger(state)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        ledger.event(TICKET.number, "verification", {"exit": 0})
    monkeypatch.setattr(sys, "argv", ["factory", "logs", "--issue", "10", "--after", "1", "--limit", "1"])
    assert cli.main() == 0
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(records) == 1 and records[0]["stage"] == "verification"


def test_report_distinguishes_a_publication_reservation_from_an_open_pr(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        for status in ("building", "reviewing", "verifying"):
            ledger.transition(TICKET.number, status)
        ledger.transition(TICKET.number, "publishing", head="b" * 40, pr_open=1)
        assert report(ledger)["open_pr_count"] == 0
        ledger.transition(
            TICKET.number,
            "ci_pending",
            pr_number=11,
            ci_status="pending",
            pr_url="https://github.com/K2alyan/aksharaMD/pull/11",
        )
        checks = {"Fast Gate (Python 3.12)": "success"}
        ledger.event(TICKET.number, "ci", checks)
        ledger.transition(TICKET.number, "ci_passed", ci_status="passed")
    summary = report(ledger)
    assert summary["open_pr_count"] == 1
    assert summary["tasks"][0]["ci_checks"] == checks


def test_draft_payload_targets_only_develop(tmp_path):
    client = GitHub.__new__(GitHub)
    client.existing = Mock(return_value=None)
    client._request = Mock(
        return_value={
            "number": 12,
            "draft": True,
            "state": "open",
            "base": {"ref": "develop", "repo": {"full_name": "K2alyan/aksharaMD"}},
            "head": {"ref": TICKET.branch, "sha": "d" * 40, "repo": {"full_name": "K2alyan/aksharaMD"}},
            "html_url": "https://github.com/K2alyan/aksharaMD/pull/12",
        }
    )
    client.draft(TICKET, "d" * 40, "Refs #10")
    payload = client._request.call_args.kwargs["body"]
    assert payload["base"] == "develop"
    assert payload["head"] == "factory/issue-10"
    assert payload["draft"] is True
    client._request.return_value["draft"] = False
    with pytest.raises(Blocked, match="open draft"):
        client.draft(TICKET, "d" * 40, "Refs #10")


def test_draft_rejects_invalid_head_before_any_github_operation():
    client = GitHub.__new__(GitHub)
    client.existing = Mock()
    client._request = Mock()
    with pytest.raises(Blocked, match="Git object ID"):
        client.draft(TICKET, "not-a-commit", "Refs #10")
    client.existing.assert_not_called()
    client._request.assert_not_called()


@pytest.mark.parametrize(
    ("draft", "base", "head"),
    [(False, "develop", TICKET.branch), (True, "main", TICKET.branch), (True, "develop", "main")],
)
def test_github_transport_blocks_out_of_policy_writes(monkeypatch, draft, base, head):
    client = GitHub.__new__(GitHub)
    invoke = Mock()
    monkeypatch.setattr("factory.adapters.invoke", invoke)
    with pytest.raises(Blocked):
        client._request("pulls", body={"draft": draft, "base": base, "head": head})
    invoke.assert_not_called()


def test_issue_client_reads_every_comment_page_and_completed_dependencies():
    client = GitHub.__new__(GitHub)
    current = {**ISSUE, "number": 10, "comments": 2}
    depended = {**ISSUE, "number": 20, "comments": 0, "state": "closed", "state_reason": "completed"}
    first, second = {"id": 1, "body": "first"}, {"id": 2, "body": "second"}
    client._request = Mock(side_effect=[current, [[first], [second]], current, depended])
    assert client.candidate(replace(TICKET, dependencies=(20,))) == (current, [first, second], {20})
    assert client._request.call_args_list[1].kwargs == {"paginate": True}


@pytest.mark.parametrize(
    "change",
    [
        {"body": "Different scope"},
        {"state": "closed"},
        {"comments": 2},
        {"labels": []},
        {"assignees": [{"login": "maintainer"}]},
    ],
)
def test_issue_client_blocks_changes_during_comment_pagination(change):
    client = GitHub.__new__(GitHub)
    initial = {**ISSUE, "number": 10, "comments": 1}
    client._request = Mock(side_effect=[initial, [[{"id": 1, "body": "Context"}]], {**initial, **change}])
    with pytest.raises(Blocked, match="changed while its comments were being retrieved"):
        client.issue_with_comments(10)


@pytest.mark.parametrize("pages", [[[{"id": 1, "body": "first"}]], [[{"id": 1, "body": "a"}] * 2]])
def test_issue_client_rejects_missing_or_duplicate_comments(pages):
    client = GitHub.__new__(GitHub)
    client._request = Mock(side_effect=[{**ISSUE, "number": 10, "comments": 2}, pages])
    with pytest.raises(Blocked, match="pagination was incomplete"):
        client.issue_with_comments(10)


def test_pr_lookup_rejects_multiple_results_for_a_task_branch():
    client = GitHub.__new__(GitHub)
    owned = {"head": {"ref": TICKET.branch, "repo": {"full_name": "K2alyan/aksharaMD"}}}
    client._request = Mock(return_value=[[owned], [owned]])
    with pytest.raises(Blocked, match="More than one PR"):
        client.existing(TICKET.branch)
    assert "state=all" in client._request.call_args.args[0]
    assert "head=K2alyan%3Afactory%2Fissue-10" in client._request.call_args.args[0]


def open_pull(body=""):
    return {
        "number": 42,
        "state": "open",
        "title": "Independent work",
        "body": body,
        "head": {"sha": "c" * 40},
    }


def test_open_pr_reference_blocks_even_without_overlapping_files():
    client = GitHub.__new__(GitHub)
    client._request = Mock(return_value=[[open_pull("Fixes #10")]])
    assert client.open_work_conflict(TICKET) == "Open PR #42 already references this issue"
    client._request.assert_called_once_with("pulls?state=open&per_page=100", paginate=True)


def test_open_pr_conflict_checks_all_file_pages_and_rename_sources():
    client = GitHub.__new__(GitHub)
    pr = open_pull("Fixes another/project#10")
    client._request = Mock(
        side_effect=[
            [[pr]],
            [
                [{"filename": "tests/test_other.py"}],
                [{"filename": "tests/test_renamed.py", "previous_filename": "TESTS/TEST_PARSER.PY"}],
            ],
            {**pr, "changed_files": 2},
        ]
    )
    assert client.open_work_conflict(TICKET) == "Open PR #42 overlaps the approved file scope"


@pytest.mark.parametrize(("changed_files", "head"), [(2, "c" * 40), (1, "d" * 40)])
def test_open_pr_conflict_check_refuses_incomplete_or_stale_file_scope(changed_files, head):
    client = GitHub.__new__(GitHub)
    pr = open_pull()
    client._request = Mock(
        side_effect=[
            [[pr]],
            [[{"filename": "tests/test_other.py"}]],
            {**pr, "changed_files": changed_files, "head": {"sha": head}},
        ]
    )
    with pytest.raises(Blocked, match="file scope could not be verified"):
        client.open_work_conflict(TICKET)


@pytest.mark.parametrize(
    ("first_status", "first_result", "expected"),
    [
        ("completed", "failure", "failed"),
        ("in_progress", None, "pending"),
        ("completed", "success", "passed"),
    ],
)
def test_check_polling_combines_duplicate_names(first_status, first_result, expected):
    client = GitHub.__new__(GitHub)
    current = {
        "name": "Fast Gate (Python 3.11)",
        "status": "completed",
        "conclusion": "success",
        "head_sha": "d" * 40,
        "app": {"slug": "github-actions"},
    }
    other = {**current, "name": "Fast Gate (Python 3.12)"}
    integration = {**current, "name": "Integration (Python 3.11)"}
    earlier = {**current, "status": first_status, "conclusion": first_result}
    client._request = Mock(return_value=[{"check_runs": [earlier]}, {"check_runs": [current, other, integration]}])
    state, checks = client.checks("d" * 40)
    assert state == expected
    assert checks[current["name"]] == first_result


def test_unscoped_content_rejected_before_staging(tmp_path):
    tree = tmp_path / "task"
    tree.mkdir()
    file = tree / ".gitattributes"
    file.write_text("* text=auto")
    baseline = {file.name: file_digest(file)}
    file.write_text("* filter=custom")
    repo = Repository.__new__(Repository)
    repo.git = Mock()
    with pytest.raises(Blocked, match="unauthorized file"):
        repo.patch(tree, TICKET, "b" * 40, baseline)
    repo.git.assert_not_called()


def test_worktree_prepares_pinned_base_and_publishes_only_sealed_commit(tmp_path, monkeypatch):
    git = shutil.which("git")
    if not git:
        pytest.skip("Git executable is unavailable")
    root = tmp_path / "controller"
    root.mkdir()
    hooks = tmp_path / "empty-hooks"
    hooks.mkdir()
    worktrees = tmp_path / "worktrees"
    worktrees.mkdir()
    tree = worktrees / str(TICKET.number)
    remote = tmp_path / "remote.git"
    relative = TICKET.paths[0]
    discarded = "tests/test_discarded.py"
    ticket = replace(TICKET, paths=(relative, discarded))
    second = replace(TICKET, number=11, paths=("tests/test_independent.py",))
    second_tree = worktrees / str(second.number)

    def local_git(*args):
        return (
            subprocess.check_output(
                [
                    git,
                    "-c",
                    f"core.hooksPath={hooks.as_posix()}",
                    "-c",
                    "user.name=Factory Test",
                    "-c",
                    "user.email=factory@example.com",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ],
                cwd=root,
            )
            .decode()
            .strip()
        )

    local_git("init", "-b", "develop")
    (root / relative).parent.mkdir()
    (root / relative).write_text("old\n", encoding="utf-8")
    local_git("add", "--", relative)
    local_git("commit", "-m", "Baseline")
    base = local_git("rev-parse", "HEAD")
    local_git("clone", "--bare", str(root), str(remote))
    local_git("commit", "--allow-empty", "-m", "Local controller differs from the integration base")
    controller_head = local_git("rev-parse", "HEAD")
    (root / ".env").write_text("SYNTHETIC_CONTROLLER_ONLY=true\n", encoding="utf-8")
    fetch_head = root / ".git" / "FETCH_HEAD"
    fetch_head.write_bytes(f"{base}\tnot-for-merge\tfixture\n".encode())
    original_fetch_head = fetch_head.read_bytes()
    monkeypatch.setattr("factory.adapters.REMOTE", str(remote))
    repo = Repository(root, hooks, worktrees)
    monkeypatch.setattr(repo, "_remote_git",
                        lambda *args, **kwargs: repo.git(root, *args))
    with pytest.raises(Blocked, match="outside its designated directory"):
        repo.prepare(ticket, tmp_path / "wrong")
    with pytest.raises(Blocked, match="not a linked worktree"):
        repo._check_linked_worktree(root)
    with ThreadPoolExecutor(2) as workers:
        first_worktree = workers.submit(repo.prepare, ticket, tree)
        second_worktree = workers.submit(repo.prepare, second, second_tree)
        head_at_prepare, baseline = first_worktree.result(timeout=30)
        other_head, other_baseline = second_worktree.result(timeout=30)
    assert head_at_prepare == base
    assert other_head == base
    assert set(baseline) == {relative, ".git"}
    assert baseline[".git"] != other_baseline[".git"]
    assert not (tree / ".env").exists() and not (second_tree / ".env").exists()
    assert fetch_head.read_bytes() == original_fetch_head
    with pytest.raises(Blocked, match="path already exists"):
        repo.prepare(ticket, tree)

    (tree / relative).write_text("new\n", encoding="utf-8")
    assert (root / relative).read_text(encoding="utf-8") == "old\n"
    assert (second_tree / relative).read_text(encoding="utf-8") == "old\n"
    (tree / discarded).write_text("discard this edit\n", encoding="utf-8")
    first_patch, _ = repo.patch(tree, ticket, base, baseline)
    assert discarded in first_patch
    (tree / discarded).unlink()
    patch, approved = repo.patch(tree, ticket, base, baseline)
    assert "-old" in patch and "+new" in patch and discarded not in patch
    assert patch.startswith(f"diff --git a/{relative} b/{relative}\n")
    ledger = Ledger(tmp_path / "state")
    with ledger.coordinator():
        assert ledger.claim(ticket, tree, 2)
        ledger.transition(ticket.number, "building", corrections=0)
        ledger.capture_diff(ticket.number, patch, approved)
    assert ledger.implementation_diff(ticket.number, 1) == patch.encode("utf-8")

    (tree / relative).write_text("after review\n", encoding="utf-8")
    repo.git(tree, "add", "--", relative)
    with pytest.raises(Blocked, match="index changed after review"):
        repo.seal(tree, ticket, base, approved)
    (tree / relative).write_text("new\n", encoding="utf-8")
    assert repo.patch(tree, ticket, base, baseline) == (patch, approved)

    git_call = repo.git

    def identity(cwd, *args, **kwargs):
        return git_call(
            cwd, "-c", "user.name=Factory Test", "-c", "user.email=factory@example.com", *args, **kwargs
        )

    repo.git = identity
    head = repo.seal(tree, ticket, base, approved)
    assert local_git("rev-parse", "develop") == controller_head
    assert local_git("rev-parse", f"{head}^{{tree}}") == approved
    assert local_git("rev-parse", ticket.branch) == head
    assert local_git("rev-parse", second.branch) == base
    cred = _stub_credential()
    repo.credential = cred
    with pytest.raises(Blocked, match="does not contain the sealed commit"):
        repo.push(ticket, base, cred)
    repo.push(ticket, head, cred)
    assert local_git(f"--git-dir={remote}", "rev-parse", "develop") == base
    assert local_git(f"--git-dir={remote}", "rev-parse", ticket.branch) == head
    with pytest.raises(Blocked, match="already exists remotely"):
        repo.push(ticket, head, cred)


def test_credential_like_scoped_content_is_rejected_before_git_add(tmp_path):
    tree = tmp_path / "task"
    tree.mkdir()
    target = tree / TICKET.paths[0]
    target.parent.mkdir()
    target.write_text("github_pat_" + "synthetic_example_only", encoding="utf-8")
    repo = Repository.__new__(Repository)
    repo.check_checkout = Mock()
    repo.git = Mock(return_value=b"")
    with pytest.raises(Blocked, match="resembles a credential"):
        repo.patch(tree, TICKET, "b" * 40, {})
    assert all(call.args[1] != "add" for call in repo.git.call_args_list)


@pytest.mark.parametrize(
    ("mode", "filename"),
    [
        ("100644", ".ssh/id_rsa"),
        ("100644", "assets/demo.pem"),
        ("100644", ".env.local"),
        ("120000", "tests/link.py"),
    ],
)
def test_worktree_rejects_private_paths_and_links_before_checkout(tmp_path, mode, filename):
    worktrees = tmp_path / "worktrees"
    worktrees.mkdir()
    root = tmp_path / "controller"
    root.mkdir()
    repo = Repository(root, tmp_path / "hooks", worktrees)
    base = "b" * 40
    repo.git = Mock(
        side_effect=[
            b"",
            b"factory.urlrewrite\nguard\0",
            b"commit\n",
            f"{mode} blob {'c' * 40}\t{filename}\0".encode(),
        ]
    )
    repo._remote_git = Mock(
        side_effect=[
            b"",
            f"{base}\trefs/heads/develop\n".encode(),
            b"",
        ]
    )
    tree = worktrees / str(TICKET.number)
    with pytest.raises(Blocked, match="Integration tree contains"):
        repo.prepare(TICKET, tree)
    assert not tree.exists()
    assert all(call.args[1] != "worktree" for call in repo.git.call_args_list)


def codex_events(verdict="implemented", **usage):
    return [
        {"type": "thread.started", "thread_id": "test-session"},
        {"type": "turn.started"},
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": json.dumps({"status": verdict})},
        },
        {"type": "turn.completed", "usage": usage},
    ]


def event_stream(events):
    return ("\n".join(json.dumps(event) for event in events) + "\n").encode("utf-8")


def test_codex_adapter_uses_supervised_execution_and_stdin(tmp_path, monkeypatch):
    task = tmp_path / "task"
    task.mkdir()
    launch = tmp_path / "control"
    launch.mkdir()
    usage = {"input_tokens": 9, "cached_input_tokens": 3, "output_tokens": 7, "reasoning_output_tokens": 2}
    invoke = Mock(return_value=Mock(returncode=0, stderr=b"", stdout=event_stream(codex_events(**usage, ignored_value="transient"))))
    monkeypatch.setattr("factory.codex.invoke", invoke)
    findings = CHANGES["findings"]
    assert CodexBuilder("codex.exe", launch).build(task, TICKET, findings, 30) == {
        **usage, "model": {"requested": "gpt-6.2-sol", "resolved": None},
    }
    args, cwd = invoke.call_args.args
    assert cwd == launch
    assert args[:3] == ["codex.exe", "exec", "--json"]
    assert args[args.index("--model") + 1] == "gpt-6.2-sol"
    assert 'forced_login_method="chatgpt"' in args
    assert args[-3:] == ["-C", str(task), "-"]
    assert "approval_policy=never" in args and "windows.sandbox=mxc" in args
    assert "--ignore-user-config" in args and "--ephemeral" in args
    assert "shell_environment_policy.inherit=none" in args
    assert any(".network.enabled=false" in item for item in args)
    assert any('".git"="deny"' in item for item in args)
    assert invoke.call_args.kwargs["timeout"] == 30
    prompt = invoke.call_args.kwargs["data"].decode()
    data = json.loads(prompt.splitlines()[-1])
    assert data == {
        "criteria": list(TICKET.criteria),
        "paths": list(TICKET.paths),
        "verification_tests": list(TICKET.tests),
        "review_findings": findings,
    }
    assert all(findings[0]["correction"] not in arg for arg in args)


@pytest.mark.parametrize(
    ("output", "message"),
    [
        (b"not-json", "Malformed Codex"),
        (event_stream(codex_events("blocked")), "reported an implementation blocker"),
        (event_stream(codex_events("unknown")), "Invalid Codex implementation verdict"),
        (event_stream(codex_events(output_tokens=-1)), "Invalid Codex token usage"),
        (event_stream(codex_events(input_tokens=True)), "Invalid Codex token usage"),
        (event_stream(codex_events()[:-1]), "verdict is missing"),
        (event_stream(codex_events()[:-1] + [{"type": "turn.failed"}]), "did not complete"),
        (event_stream(codex_events() + [{"type": "turn.completed"}]), "events after"),
    ],
)
def test_codex_rejects_invalid_or_blocked_implementation(output, message):
    with pytest.raises(Blocked, match=message):
        implementation_usage(output)


def test_codex_rejects_credential_like_prompt_before_launch(tmp_path, monkeypatch):
    invoke = Mock()
    monkeypatch.setattr("factory.codex.invoke", invoke)
    fake = "github_pat_" + "synthetic_value_for_test"
    ticket = replace(TICKET, criteria=(fake,))
    with pytest.raises(Blocked, match="prompt data resembles a credential"):
        CodexBuilder("codex.exe", tmp_path).build(tmp_path, ticket, [], 10)
    invoke.assert_not_called()


def test_codex_timeout_is_propagated_without_retry(tmp_path, monkeypatch):
    invoke = Mock(side_effect=Blocked("Codex implementation timed out after 1s"))
    monkeypatch.setattr("factory.codex.invoke", invoke)
    with pytest.raises(Blocked, match="timed out"):
        CodexBuilder("codex.exe", tmp_path).build(tmp_path, TICKET, [], 1)
    assert invoke.call_count == 1


@pytest.mark.parametrize(
    "changes",
    [{"location": ""}, {"file": "tests/test_other.py"}, {"correction": "github_pat_" + "synthetic_value"}],
)
def test_codex_rejects_invalid_correction_findings_before_launch(tmp_path, monkeypatch, changes):
    invoke = Mock()
    monkeypatch.setattr("factory.codex.invoke", invoke)
    findings = [{**CHANGES["findings"][0], **changes}]
    with pytest.raises(Blocked, match="Invalid or sensitive review finding"):
        CodexBuilder("codex.exe", tmp_path).build(tmp_path, TICKET, findings, 10)
    invoke.assert_not_called()


def test_workflow_blocks_correction_if_the_reviewed_tree_changed(tmp_path):
    ledger = Ledger(tmp_path / "state")
    workspace = tmp_path / "workspace"
    workflow = make_workflow(ledger)
    workflow.agents.review.return_value = CHANGES
    workflow.repo.patch.side_effect = [("+reviewed\n", "a" * 40), ("+changed\n", "b" * 40)]
    with ledger.coordinator():
        assert ledger.claim(TICKET, workspace, 2)
        workflow.run(TICKET, workspace)
        row = ledger.list()[0]
    assert row["status"] == "blocked"
    assert row["failure"] == "Reviewed files changed before the correction attempt"
    workflow.agents.build.assert_called_once()
    workflow.verification.run.assert_not_called()
    workflow.github.draft.assert_not_called()


@pytest.mark.parametrize("captured", [None, b"different patch\n"])
def test_workflow_requires_the_captured_patch_before_review(tmp_path, monkeypatch, captured):
    ledger = Ledger(tmp_path / "state")
    path = tmp_path / "workspace"
    workflow = make_workflow(ledger)
    monkeypatch.setattr(ledger, "implementation_diff", Mock(return_value=captured))
    with ledger.coordinator():
        assert ledger.claim(TICKET, path, 2)
        workflow.run(TICKET, path)
        row = ledger.list()[0]
        assert row["status"] == "blocked"
        assert row["failure"] == "Captured diff differs from the implementation patch"
    workflow.agents.review.assert_not_called()
    workflow.verification.run.assert_not_called()
    workflow.github.draft.assert_not_called()


@pytest.mark.parametrize("stage", ["checkout", "codex"])
def test_workflow_blocks_implementation_without_advancing(tmp_path, monkeypatch, stage):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    ledger = Ledger(tmp_path / "state")
    workflow = make_workflow(ledger)
    workflow.agents = Agents("codex.exe", "claude.exe", tmp_path)
    invoke = Mock(return_value=Mock(returncode=0, stderr=b"", stdout=event_stream(codex_events("blocked"))))
    monkeypatch.setattr("factory.codex.invoke", invoke)
    if stage == "checkout":
        workflow.repo.validate_checkout.side_effect = Blocked("Task worktree head changed")

    with ledger.coordinator():
        assert ledger.claim(TICKET, workspace, 2)
        workflow.run(TICKET, workspace)
        row = ledger.list()[0]
        assert row["status"] == "blocked"
        expected = (
            "Task worktree head changed" if stage == "checkout" else "reported an implementation blocker"
        )
        assert expected in row["failure"]

    assert invoke.call_count == (stage == "codex")
    workflow.repo.patch.assert_not_called()
    workflow.verification.run.assert_not_called()
    workflow.repo.push.assert_not_called()
    workflow.github.draft.assert_not_called()


def verification_fixture(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "tests").mkdir(parents=True)
    for name in (*TICKET.tests, *FAST_TESTS):
        (workspace / name).write_text("def test_example(): pass\n", encoding="utf-8")
    boundary = Mock()
    boundary.python = sys.executable
    boundary.command.side_effect = lambda _path, *args, **_kwargs: args
    monkeypatch.setattr("factory.verification.shutil.which", lambda _name: "uv")
    ledger = Ledger(tmp_path / "state")
    return Verification(boundary, ledger), workspace, ledger


def passing_verification(args):
    for arg in args:
        if arg.startswith("--junitxml="):
            selected = [name for name in args if name.startswith("tests/test_") and name.endswith(".py")]
            cases = "".join(f'<testcase file="{name}" name="test_example"/>' for name in selected)
            Path(arg.split("=", 1)[1]).write_text(
                f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8"
            )
    return Mock(returncode=0, stdout=b"transient check output", stderr=b"transient stderr")


def test_workflow_wires_agent_feedback_verification_publication_and_ci(tmp_path, monkeypatch):
    engine, workspace, ledger = verification_fixture(tmp_path, monkeypatch)
    control = tmp_path / "control"
    control.mkdir()
    workflow = make_workflow(ledger)
    workflow.agents = Agents("codex.exe", "claude.exe", control)
    workflow.verification = engine
    workflow.repo.patch.side_effect = [
        ("+first\n", "a" * 40),
        ("+first\n", "a" * 40),
        ("+corrected\n", "c" * 40),
        ("+corrected\n", "c" * 40),
        ("+corrected\n", "c" * 40),
    ]
    codex = Mock(return_value=Mock(returncode=0, stderr=b"", stdout=event_stream(codex_events(output_tokens=11))))

    def review(_args, _cwd, **options):
        attempt = claude.call_count
        patch = json.loads(options["data"])["diff"]
        assert ledger.implementation_diff(TICKET.number, attempt) == patch.encode("utf-8")
        assert ledger.list()[0]["status"] == "reviewing"
        verdict, tokens = [(CHANGES, 4), (APPROVED, 6)][attempt - 1]
        return Mock(returncode=0, stderr=b"", stdout=claude_model_result(verdict, usage={"output_tokens": tokens}))

    claude = Mock(side_effect=review)
    checks = Mock(side_effect=lambda args, *_rest, **_options: passing_verification(args))
    monkeypatch.setattr("factory.codex.invoke", codex)
    monkeypatch.setattr("factory.claude.invoke", claude)
    monkeypatch.setattr("factory.verification.invoke", checks)

    with ledger.coordinator():
        assert ledger.claim(TICKET, workspace, 2)
        workflow.run(TICKET, workspace)
        assert ledger.list()[0]["status"] == "ci_pending"
        workflow.github.checks.return_value = ("passed", {"Fast Gate (Python 3.12)": "success"})
        workflow.poll_ci()
        summary = report(ledger, TICKET.number)["tasks"][0]
        events = ledger.detail(TICKET.number)["events"]

    build_payloads = [
        json.loads(call.kwargs["data"].decode().splitlines()[-1]) for call in codex.call_args_list
    ]
    assert [payload["review_findings"] for payload in build_payloads] == [[], CHANGES["findings"]]
    assert [payload["verification_tests"] for payload in build_payloads] == [list(TICKET.tests)] * 2
    workflow.repo.validate_checkout.assert_called_once_with(workspace, TICKET, "b" * 40, {})
    assert [payload["paths"] for payload in build_payloads] == [list(TICKET.paths)] * 2
    review_payloads = [json.loads(call.kwargs["data"]) for call in claude.call_args_list]
    assert [payload["diff"] for payload in review_payloads] == ["+first\n", "+corrected\n"]
    captures = [event["details"] for event in events if event["stage"] == "diff_captured"]
    assert [capture["attempt"] for capture in captures] == [1, 2]
    assert [capture["tree"] for capture in captures] == ["a" * 40, "c" * 40]
    review_results = [
        event["details"] for event in events if event["stage"] == "reviewer" and "verdict" in event["details"]
    ]
    assert [(result["attempt"], result["tree"]) for result in review_results] == [
        (1, "a" * 40),
        (2, "c" * 40),
    ]
    assert all(payload["criteria"] == list(TICKET.criteria) for payload in build_payloads + review_payloads)
    assert checks.call_count == 6
    workflow.repo.seal.assert_called_once_with(workspace, TICKET, "b" * 40, "c" * 40)
    push_args = workflow.repo.push.call_args
    assert push_args.args[:2] == (TICKET, "d" * 40)
    workflow.github.draft.assert_called_once()
    ticket, head, body = workflow.github.draft.call_args.args
    assert (ticket, head) == (TICKET, "d" * 40)
    assert all(
        fragment in body
        for fragment in (
            "Refs #10",
            TICKET.criteria[0],
            TICKET.paths[0],
            "approved attempt 2",
            "Assert the parsed value",
            "targeted: passed",
            "Known limitations",
        )
    )
    assert [event["details"]["to"] for event in events if event["stage"] == "transition"] == [
        "claimed",
        "preparing",
        "building",
        "reviewing",
        "building",
        "reviewing",
        "verifying",
        "publishing",
        "ci_pending",
        "ci_passed",
    ]
    assert summary["usage"] == {"codex": {"output_tokens": 22}, "claude": {"output_tokens": 10}}
    assert all(item["status"] == "passed" for item in summary["verification"].values())
    assert [event["details"] for event in events if event["stage"] == "worktree"] == [
        {"branch": TICKET.branch, "base": "b" * 40}
    ]


def test_verification_records_checks_and_test_counts(tmp_path, monkeypatch):
    engine, workspace, ledger = verification_fixture(tmp_path, monkeypatch)

    def run(args, cwd, **options):
        assert cwd == options["scratch"]
        assert options["offline"] and not options["check"]
        assert options["timeout"] == 25
        return passing_verification(args)

    invoke = Mock(side_effect=run)
    monkeypatch.setattr("factory.verification.invoke", invoke)
    with ledger.coordinator():
        assert ledger.claim(TICKET, workspace, 2)
        engine.run(TICKET, workspace, lambda: 25)
        records = [
            event["details"]
            for event in ledger.detail(TICKET.number)["events"]
            if event["stage"] == "verification"
        ]
    assert [record["check"] for record in records[::2]] == [
        "targeted",
        "lock",
        "lint",
        "types",
        "security",
        "fast_tests",
    ]
    assert [record["status"] for record in records[1::2]] == ["passed"] * 6
    assert all(record["exit"] == 0 and record["duration_ms"] >= 0 for record in records[1::2])
    assert records[1]["passed"] == 1
    assert records[-1]["passed"] == 2
    assert len({call.kwargs["scratch"] for call in invoke.call_args_list}) == 6
    assert "--junitxml=<scratch>/targeted.xml" in " ".join(records[0]["command"]).replace("\\", "/")
    assert "transient" not in json.dumps(records)
    assert not list(ledger.directory.glob("verify-*"))


def test_verification_failure_records_exit_and_stops_remaining_checks(tmp_path, monkeypatch):
    engine, workspace, ledger = verification_fixture(tmp_path, monkeypatch)
    invoke = Mock(return_value=Mock(returncode=1, stdout=b"raw check output"))
    monkeypatch.setattr("factory.verification.invoke", invoke)
    with ledger.coordinator():
        assert ledger.claim(TICKET, workspace, 2)
        with pytest.raises(Blocked, match="targeted failed with exit 1"):
            engine.run(TICKET, workspace, lambda: 20)
        event = ledger.detail(TICKET.number)["events"][-1]["details"]
    assert event["check"] == "targeted" and event["status"] == "failed" and event["exit"] == 1
    assert "raw check output" not in json.dumps(event)
    invoke.assert_called_once()


def test_verification_preserves_timeout_when_scratch_cleanup_is_delayed(tmp_path, monkeypatch):
    engine, workspace, ledger = verification_fixture(tmp_path, monkeypatch)
    locked = tmp_path / "locked"
    locked.mkdir()
    temporary = Mock(name="temporary")
    temporary.name = str(locked)
    monkeypatch.setattr("factory.verification.TemporaryDirectory", Mock(return_value=temporary))
    monkeypatch.setattr("factory.verification.time.sleep", Mock())
    monkeypatch.setattr(
        "factory.verification.invoke", Mock(side_effect=Blocked("Verification targeted timed out"))
    )
    with ledger.coordinator():
        assert ledger.claim(TICKET, workspace, 2)
        with pytest.raises(Blocked, match="targeted timed out"):
            engine.run(TICKET, workspace, lambda: 1)
        checks = [
            event["details"]
            for event in ledger.detail(TICKET.number)["events"]
            if event["stage"] == "verification"
        ]
    assert checks[-2]["status"] == "failed" and checks[-2]["exit"] is None
    assert checks[-1]["status"] == "deferred"
    assert temporary.cleanup.call_count == 2


@pytest.mark.parametrize(
    ("xml", "reason"),
    [
        (
            '<testsuite><testcase file="tests/test_parser.py"><skipped/></testcase></testsuite>',
            "No passing verification cases",
        ),
        ('<testsuite><testcase file="tests/test_other.py"/></testsuite>', "unexpected test file"),
        (
            '<testsuite><testcase file="tests/test_parser.py"><error/></testcase></testsuite>',
            "contains a failed test",
        ),
        ("<testsuite>", "missing or invalid"),
        ("<!DOCTYPE testsuite><testsuite/>", "missing or invalid"),
    ],
)
def test_verification_rejects_invalid_or_nonpassing_reports(tmp_path, xml, reason):
    report = tmp_path / "report.xml"
    report.write_text(xml, encoding="utf-8")
    with pytest.raises(Blocked, match=reason):
        read_test_report(report, TICKET.paths)


def scheduler_fixture(tmp_path, tickets, parallel=2):
    ledger = Ledger(tmp_path / "state")
    github = Mock()
    github.candidate.return_value = (ISSUE, [], set())
    github.existing.return_value = None
    github.open_work_conflict.return_value = None
    workflow = Mock()
    config = Config(parallel, 2, 30, 60, {ticket.number: ticket for ticket in tickets})
    scheduler = Scheduler(config, ledger, github, workflow, tmp_path / "worktrees", threading.Event())
    return scheduler, ledger, github, workflow


def test_scheduler_fills_two_independent_slots_and_refills_on_completion(tmp_path):
    overlap = replace(TICKET, number=11)
    independent = replace(TICKET, number=12, priority=17, paths=("tests/test_independent.py",))
    waiting = replace(TICKET, number=13, priority=16, paths=("tests/test_waiting.py",))
    scheduler, ledger, github, workflow = scheduler_fixture(tmp_path, (TICKET, overlap, independent, waiting))
    entered = {number: threading.Event() for number in (10, 11, 12, 13)}
    release = {number: threading.Event() for number in entered}

    def worker(ticket, path):
        assert path == scheduler.worktrees / str(ticket.number)
        entered[ticket.number].set()
        assert release[ticket.number].wait(15)
        ledger.transition(ticket.number, "blocked", failure="Fixture finished")

    workflow.run.side_effect = worker
    with ledger.coordinator(), ThreadPoolExecutor(1) as monitor:
        future = monitor.submit(scheduler.run)
        try:
            assert entered[10].wait(10) and entered[12].wait(10)
            assert not entered[11].is_set() and not entered[13].is_set()
            assert [call.args[0].number for call in github.candidate.call_args_list] == [10, 11, 12]
            release[10].set()
            # The configured 60-second polling interval must not delay a free slot.
            assert entered[11].wait(10)
            assert not entered[13].is_set()
        finally:
            ledger.stop_file.touch()
            for event in release.values():
                event.set()
            future.result(timeout=10)
        assert [row["issue"] for row in ledger.list()] == [10, 11, 12]
    assert scheduler.cancelled.is_set()


def test_scheduler_recovers_an_escaped_worker_failure_and_continues(tmp_path):
    second = replace(TICKET, number=11, paths=("tests/test_independent.py",))
    scheduler, ledger, _, workflow = scheduler_fixture(tmp_path, (TICKET, second), parallel=1)

    def worker(ticket, _path):
        if ticket.number == TICKET.number:
            for status in ("building", "reviewing", "verifying"):
                ledger.transition(ticket.number, status)
            ledger.transition(ticket.number, "publishing", head="d" * 40, pr_open=1)
            raise RuntimeError("transient worker details")
        ledger.transition(ticket.number, "blocked", failure="Fixture finished")
        ledger.stop_file.touch()

    workflow.run.side_effect = worker
    with ledger.coordinator(), ThreadPoolExecutor(1) as monitor:
        future = monitor.submit(scheduler.run)
        try:
            future.result(timeout=10)
        finally:
            ledger.stop_file.touch()
        first, last = ledger.list()
    assert (first["status"], first["head"], first["pr_open"]) == ("interrupted", "d" * 40, 1)
    assert first["failure"] == "Factory worker exited with RuntimeError"
    assert last["status"] == "blocked"
    assert [call.args[0].number for call in workflow.run.call_args_list] == [10, 11]


def test_scheduler_rechecks_stop_after_github_planning_before_claim(tmp_path):
    scheduler, ledger, github, workflow = scheduler_fixture(tmp_path, (TICKET,))

    def candidate(_ticket):
        ledger.stop_file.touch()
        return ISSUE, [], set()

    github.candidate.side_effect = candidate
    with ledger.coordinator():
        scheduler.run()
        assert ledger.list() == []
    workflow.run.assert_not_called()


def test_scheduler_settles_a_claim_if_stop_arrives_before_submit(tmp_path, monkeypatch):
    scheduler, ledger, _, workflow = scheduler_fixture(tmp_path, (TICKET,))
    claim = ledger.claim

    def claim_and_stop(*args):
        result = claim(*args)
        ledger.stop_file.touch()
        return result

    monkeypatch.setattr(ledger, "claim", claim_and_stop)
    with ledger.coordinator():
        scheduler.run()
        task = ledger.list()[0]
    assert task["status"] == "interrupted"
    assert task["failure"] == "Operator stopped factory before worker submission"
    workflow.run.assert_not_called()


def test_scheduler_polls_ci_while_its_worker_is_busy(tmp_path):
    scheduler, ledger, _, workflow = scheduler_fixture(tmp_path, (TICKET,), parallel=1)
    scheduler.config = replace(scheduler.config, poll_seconds=1)
    working = threading.Event()
    polled_while_working = threading.Event()
    release = threading.Event()

    def worker(ticket, _path):
        working.set()
        assert release.wait(10)
        ledger.transition(ticket.number, "blocked", failure="Fixture finished")

    def poll():
        if working.is_set():
            polled_while_working.set()

    workflow.run.side_effect = worker
    workflow.poll_ci.side_effect = poll
    with ledger.coordinator(), ThreadPoolExecutor(1) as monitor:
        future = monitor.submit(scheduler.run)
        try:
            assert polled_while_working.wait(5)
        finally:
            ledger.stop_file.touch()
            release.set()
            future.result(timeout=10)


def test_idle_scheduler_observes_stop_without_waiting_for_full_poll_interval(tmp_path):
    scheduler, ledger, _, workflow = scheduler_fixture(tmp_path, ())
    polled = threading.Event()
    workflow.poll_ci.side_effect = polled.set
    with ledger.coordinator(), ThreadPoolExecutor(1) as monitor:
        future = monitor.submit(scheduler.run)
        try:
            assert polled.wait(10)
        finally:
            ledger.stop_file.touch()
        future.result(timeout=3)
    workflow.run.assert_not_called()


def test_console_interrupt_requests_cooperative_shutdown():
    cancelled = ShutdownEvent()
    previous = signal.getsignal(signal.SIGINT)
    with console_shutdown(cancelled):
        signal.raise_signal(signal.SIGINT)
        assert cancelled.is_set() and cancelled.interrupted
    assert signal.getsignal(signal.SIGINT) == previous


def test_wait_for_stop_observes_marker_without_waiting_for_ci_interval(tmp_path):
    marker = tmp_path / "stop"
    cancelled = ShutdownEvent()
    with ThreadPoolExecutor(1) as worker:
        result = worker.submit(wait_for_stop, cancelled, marker, 60)
        marker.touch()
        assert result.result(timeout=3) is True


@pytest.mark.parametrize("boundary", ["eligibility", "verification", "seal", "push", "draft"])
def test_task_stop_respects_publication_boundaries(tmp_path, boundary):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger)
        checkpoint = {
            "eligibility": workflow.github.existing,
            "verification": workflow.verification.run,
            "seal": workflow.repo.seal,
            "push": workflow.repo.push,
            "draft": workflow.github.draft,
        }[boundary]

        def stop_at_boundary(*_args):
            ledger.stop_file.touch()
            return checkpoint.return_value

        checkpoint.side_effect = stop_at_boundary
        workflow.run(TICKET, tmp_path / "tree")
        task = ledger.list()[0]
    if boundary == "draft":
        assert task["status"] == "ci_pending" and task["pr_number"] == 11
    else:
        assert task["status"] == "interrupted"
        workflow.github.draft.assert_not_called()
    if boundary in {"eligibility", "verification", "seal"}:
        workflow.repo.push.assert_not_called()
    if boundary in {"seal", "push", "draft"}:
        assert task["head"] == "d" * 40 and task["pr_open"] == 1
    if boundary == "eligibility":
        workflow.repo.prepare.assert_not_called()
    if boundary == "verification":
        assert workflow.repo.patch.call_count == 2
        workflow.repo.seal.assert_not_called()


def test_keyboard_interrupt_is_recorded_before_leaving_one_shot_worker(tmp_path):
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        workflow = make_workflow(ledger)
        workflow.agents.build.side_effect = KeyboardInterrupt
        with pytest.raises(KeyboardInterrupt):
            workflow.run(TICKET, tmp_path / "tree")
        assert ledger.list()[0]["status"] == "interrupted"
        workflow.repo.push.assert_not_called()


@pytest.mark.parametrize(
    ("draft", "state", "head", "expected"),
    [
        (True, "open", "d" * 40, "ci_pending"),
        (False, "open", "d" * 40, "interrupted"),
        (True, "closed", "d" * 40, "interrupted"),
        (True, "open", "b" * 40, "interrupted"),
        (None, None, "d" * 40, "interrupted"),
    ],
)
def test_recover_cli_reconciles_only_matching_open_draft(
    tmp_path, monkeypatch, capsys, draft, state, head, expected
):
    from factory import __main__ as cli

    ledger = Ledger(tmp_path)
    other = replace(TICKET, number=12, paths=("tests/test_other.py",))
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "tree", 2)
        assert ledger.claim(other, tmp_path / "other", 2)
        for status in ("building", "reviewing", "verifying"):
            ledger.transition(TICKET.number, status)
        ledger.transition(TICKET.number, "publishing", head="d" * 40, pr_open=1)
    ledger.stop_file.touch()
    github = Mock()
    matching_pr = {
        "number": 11,
        "draft": draft,
        "state": state,
        "html_url": "https://github.com/K2alyan/aksharaMD/pull/11",
        "head": {"ref": TICKET.branch, "sha": head, "repo": {"full_name": "K2alyan/aksharaMD"}},
        "base": {"ref": "develop", "repo": {"full_name": "K2alyan/aksharaMD"}},
    }
    github.existing.return_value = matching_pr if draft is not None else None
    github.validate_pr.side_effect = GitHub.validate_pr
    monkeypatch.setattr(cli, "GitHub", lambda _root: github)
    monkeypatch.setattr(cli, "state_directory", lambda: tmp_path)
    monkeypatch.setattr(cli, "doctor", Mock(side_effect=AssertionError("Recovery must not start agents")))
    monkeypatch.setattr(
        cli, "load_config", Mock(side_effect=AssertionError("Recovery must not load the queue"))
    )
    monkeypatch.setattr(sys, "argv", ["factory", "recover", "--issue", str(TICKET.number)])
    assert cli.main() == int(draft is not None and expected == "interrupted")
    selected, untouched = ledger.list()
    assert selected["status"] == expected
    assert selected["head"] == "d" * 40 and selected["pr_open"] == 1
    assert untouched["status"] == "claimed"
    assert ledger.stop_file.exists()
    assert [item["issue"] for item in json.loads(capsys.readouterr().out)] == [TICKET.number]
    github.draft.assert_not_called()
