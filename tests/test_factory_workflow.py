"""Exercise the real controller and Git with provider subprocesses mocked."""

import json
import shutil
import subprocess
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from factory.adapters import CI_GATES, GitHub, Repository, task_ref
from factory.policy import Blocked, Config
from factory.state import Ledger
from factory.verification import FAST_TESTS, Verification
from factory.workflow import Agents, Workflow
from tests.test_factory import (
    APPROVED,
    CHANGES,
    ISSUE,
    TICKET,
    _stub_credential,
    claude_model_result,
    codex_events,
    event_stream,
    passing_verification,
)


@pytest.mark.parametrize(
    ("scenario", "outcome", "builds", "checks"),
    [
        ("success", "ci_passed", 2, 6),
        ("cancelled_ci", "ci_cancelled", 1, 6),
        ("failed_ci", "ci_failed", 1, 6),
        ("interrupted_post", "ci_passed", 1, 6),
        ("stale_issue", "blocked", 1, 6),
        ("changed_worktree", "blocked", 1, 0),
        ("invalid_review", "blocked", 1, 0),
        ("correction_limit", "blocked", 3, 0),
        ("verification_failure", "blocked", 1, 1),
        ("sensitive_path", "blocked", 1, 0),
        ("binary", "blocked", 1, 0),
        ("credential", "blocked", 1, 0),
        ("unprotected", "blocked", 1, 6),
        ("rewritten_remote", "interrupted", 1, 6),
        ("post_push_conflict", "interrupted", 1, 6),
    ],
)
def test_factory_workflow_with_real_git(tmp_path, monkeypatch, scenario, outcome, builds, checks):
    git = shutil.which("git.exe") or shutil.which("git")
    if git is None:
        pytest.skip("Git is unavailable")
    controller = tmp_path / "controller"
    controller.mkdir()
    worktrees = tmp_path / "worktrees"
    worktrees.mkdir()
    hooks = tmp_path / "empty-hooks"
    hooks.mkdir()
    remote = tmp_path / "remote.git"
    path = worktrees / str(TICKET.number)

    def local_git(*args):
        return (
            subprocess.check_output([git, "-c", f"core.hooksPath={hooks.as_posix()}", *args], cwd=controller)
            .decode()
            .strip()
        )

    local_git("init", "-b", "develop")
    local_git("config", "user.name", "Factory Test")
    local_git("config", "user.email", "factory@example.invalid")
    (controller / "tests").mkdir()
    for name in (*TICKET.tests, *FAST_TESTS):
        (controller / name).write_bytes(b"def test_old():\n    assert True\n")
    local_git("add", "tests")
    local_git("-c", "commit.gpgsign=false", "commit", "-m", "Fixture base")
    base = local_git("rev-parse", "HEAD")
    local_git("branch", "main")
    local_git("clone", "--bare", str(controller), str(remote))
    monkeypatch.setattr("factory.adapters.REMOTE", str(remote))

    ledger = Ledger(tmp_path / "state")
    credential = _stub_credential()
    repo = Repository(controller, hooks, worktrees, credential=credential)
    monkeypatch.setattr(repo, "_remote_git",
                        lambda *args, **kwargs: repo.git(controller, *args))
    github = GitHub.__new__(GitHub)
    github.require_publisher_policy = Mock()
    receipt = None
    posts = []
    builds_seen = []
    review_inputs = []
    ci_reads = 0
    check_runs = []

    def request(endpoint, *, paginate=False, body=None):
        nonlocal receipt, ci_reads
        if endpoint == f"issues/{TICKET.number}":
            current_body = (
                "Stale after the local checks" if check_runs and scenario == "stale_issue" else ISSUE["body"]
            )
            return {**ISSUE, "number": TICKET.number, "comments": 0, "body": current_body}
        if endpoint.startswith(f"issues/{TICKET.number}/comments?"):
            assert paginate
            return [[]]
        if endpoint.startswith("pulls?state=all"):
            return [[receipt] if receipt else []]
        if endpoint.startswith("pulls?state=open"):
            return [[]]
        if endpoint.endswith("/protection"):
            return {
                "required_pull_request_reviews": {
                    "required_approving_review_count": 1, "dismiss_stale_reviews": True,
                },
                "required_status_checks": {
                    "strict": True,
                    "checks": [{"context": name, "app_id": 15368} for name in sorted(CI_GATES)],
                },
                "enforce_admins": {"enabled": True},
                "allow_force_pushes": {"enabled": False},
                "allow_deletions": {"enabled": False},
            }
        if endpoint.startswith("branches/"):
            branch = endpoint.split("/")[1]
            return {"name": branch, "protected": scenario != "unprotected" or branch != "develop"}
        if endpoint == "pulls":
            assert body and body["draft"] is True and body["base"] == "develop"
            assert body["head"] == TICKET.branch
            assert len(posts) == 0
            posts.append(body)
            head = local_git(f"--git-dir={remote}", "rev-parse", task_ref(body["head"]))
            receipt = {
                "number": 81,
                "state": "open",
                "draft": True,
                "base": {"ref": "develop", "repo": {"full_name": "K2alyan/aksharaMD"}},
                "head": {"ref": TICKET.branch, "sha": head, "repo": {"full_name": "K2alyan/aksharaMD"}},
                "html_url": "https://github.com/K2alyan/aksharaMD/pull/81",
            }
            if scenario == "interrupted_post":
                raise Blocked("GitHub draft response timed out")
            return receipt
        if endpoint == "pulls/81":
            return receipt
        if receipt and endpoint.startswith(f"commits/{receipt['head']['sha']}/check-runs?"):
            ci_reads += 1
            if ci_reads == 1:
                raise Blocked("GitHub CI temporarily unavailable")
            conclusion = {"cancelled_ci": "cancelled", "failed_ci": "failure"}.get(scenario, "success")
            entries = [
                {
                    "name": name,
                    "status": "completed",
                    "conclusion": conclusion,
                    "head_sha": receipt["head"]["sha"],
                    "app": {"slug": "github-actions"},
                }
                for name in sorted(CI_GATES)
            ]
            return [{"check_runs": entries if ci_reads > 2 else []}]
        raise AssertionError(endpoint)

    github._request = request
    if scenario == "post_push_conflict":
        github.open_work_conflict = lambda ticket: (
            "Overlapping PR appeared during push" if repo.remote_task_head(ticket.branch) else None
        )

    def codex(_args, _cwd, **options):
        builds_seen.append(json.loads(options["data"].splitlines()[-1]))
        attempt = len(builds_seen)
        (path / TICKET.paths[0]).write_bytes(f"def test_new():\n    assert {attempt} > 0\n".encode())
        if scenario == "sensitive_path":
            (path / ".github").mkdir()
            (path / ".github" / "workflows.yml").write_bytes(b"name: unapproved")
        if scenario == "binary":
            (path / TICKET.paths[0]).write_bytes(b"\x00\xff")
        if scenario == "credential":
            (path / TICKET.paths[0]).write_text("github_pat_" + "synthetic_value", encoding="utf-8")
        return SimpleNamespace(returncode=0, stderr=b"", stdout=event_stream(codex_events(output_tokens=1)))

    def claude(_args, _cwd, **options):
        review_inputs.append(json.loads(options["data"])["diff"])
        if scenario == "changed_worktree":
            (path / TICKET.paths[0]).write_bytes(b"def test_different():\n    assert True\n")
        if scenario == "invalid_review":
            return SimpleNamespace(returncode=0, stderr=b"", stdout=claude_model_result({"verdict": "unknown", "findings": []}))
        needs_changes = scenario == "correction_limit" or (scenario == "success" and len(review_inputs) == 1)
        return SimpleNamespace(returncode=0, stderr=b"", stdout=claude_model_result(CHANGES if needs_changes else APPROVED))

    def verify(args, _cwd, **_options):
        check_runs.append(args)
        assert (path / TICKET.paths[0]).read_bytes() == (
            f"def test_new():\n    assert {len(builds_seen)} > 0\n".encode()
        )
        if scenario == "verification_failure":
            return SimpleNamespace(returncode=1)
        if scenario == "rewritten_remote":
            local_git("config", "url.https://example.invalid/.pushInsteadOf", str(remote))
        return passing_verification(args)

    boundary = Mock()
    boundary.python = "python.exe"
    boundary.command.side_effect = lambda _path, *args, **_options: args
    monkeypatch.setattr("factory.codex.invoke", codex)
    monkeypatch.setattr("factory.claude.invoke", claude)
    monkeypatch.setattr("factory.verification.invoke", verify)
    workflow = Workflow(
        Config(2, 2, 90, 10, {TICKET.number: TICKET}),
        ledger,
        github,
        repo,
        Agents("codex.exe", "claude.exe", hooks),
        Verification(boundary, ledger),
        threading.Event(),
        credential,
    )
    with ledger.coordinator():
        assert ledger.claim(TICKET, path, 2)
        workflow.run(TICKET, path)
    if outcome.startswith("ci_"):
        with Ledger(ledger.directory).coordinator():
            if scenario == "interrupted_post":
                assert ledger.list()[0]["status"] == "interrupted"
                workflow.poll_ci()
            for expected in ("unavailable", "pending", outcome.removeprefix("ci_")):
                workflow.poll_ci()
                assert ledger.list()[0]["ci_status"] == expected
        assert len(posts) == 1
        assert ledger.list()[0]["head"] == receipt["head"]["sha"]
        assert local_git(f"--git-dir={remote}", "rev-parse", f"{receipt['head']['sha']}^1") == base
        revision = next(
            event["details"]
            for event in ledger.events(TICKET.number)
            if event["stage"] == "verification_revision"
        )
        assert (
            local_git(f"--git-dir={remote}", "rev-parse", f"{receipt['head']['sha']}^{{tree}}")
            == revision["tree"]
        )
        sections = (
            "Refs #10",
            "Acceptance criteria",
            "Implementation summary",
            "Independent review",
            "Local verification",
            "Known limitations",
        )
        assert all(section in posts[0]["body"] for section in sections)
    else:
        assert not posts
        remote_ref = local_git(f"--git-dir={remote}", "for-each-ref", task_ref(TICKET.branch))
        assert bool(remote_ref) == (scenario == "post_push_conflict")
        reasons = {
            "stale_issue": "changed since the approved scope",
            "changed_worktree": "changed before verification",
            "invalid_review": "Invalid review verdict",
            "correction_limit": "Independent review correction limit reached",
            "verification_failure": "Verification targeted failed",
            "sensitive_path": "unauthorized directory",
            "binary": "not UTF-8 text",
            "credential": "resembles a credential",
            "unprotected": "protection could not be verified for develop",
            "rewritten_remote": "publication destination was rewritten",
            "post_push_conflict": "Overlapping PR appeared during push",
        }
        assert reasons[scenario] in ledger.list()[0]["failure"]
    assert ledger.list()[0]["status"] == outcome
    assert len(builds_seen) == builds and len(check_runs) == checks
    for attempt, reviewed in enumerate(review_inputs, 1):
        assert ledger.implementation_diff(TICKET.number, attempt) == reviewed.encode()
    if scenario == "success":
        assert builds_seen[1]["review_findings"] == CHANGES["findings"]
        assert "--no-respect-gitignore" in check_runs[2]
        assert CHANGES["findings"][0]["correction"] in posts[0]["body"]
    for branch in ("main", "develop"):
        assert local_git(f"--git-dir={remote}", "rev-parse", branch) == base


def test_integration_installs_pinned_uv_before_full_suite():
    from pathlib import Path

    import yaml

    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["integration"]["steps"]
    commands = [step.get("run", "") for step in steps]
    suite = next(i for i, command in enumerate(commands) if "pytest tests/" in command)
    assert "pip install uv==0.11.24" in commands[:suite]
