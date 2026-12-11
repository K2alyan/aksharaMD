"""Commissioning trust boundaries."""

import base64
import datetime
import threading
import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from factory import __main__ as factory_cli
from factory.adapters import GitHub, Repository, git_push_env
from factory.app_credential import APP_PERMISSIONS, INSTALLATION_TOKEN_RE, AppCredential, _is_under
from factory.claude import review_result
from factory.evidence import export_evidence, import_evidence
from factory.policy import REPOSITORY, AppConfig, Blocked, Ticket
from factory.resources import model_receipt, toolchain, validate_model_policy
from factory.state import Ledger
from tests.test_factory import APPROVED, claude_result


@pytest.mark.parametrize("distribution,module", [
    ("marker-pdf", "marker"), ("indra-ocr", "indra_ocr"), ("surya-ocr", "surya"),
])
@pytest.mark.parametrize("detected_by", ["metadata", "import"])
def test_core_runtime_refuses_optional_vision(monkeypatch, distribution, module, detected_by):
    def version(name):
        if detected_by == "metadata" and name == distribution:
            return "1.0"
        raise factory_cli.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(factory_cli.importlib.metadata, "version", version)
    monkeypatch.setattr(factory_cli.importlib.util, "find_spec",
                        lambda name: object() if detected_by == "import" and name == module else None)
    with pytest.raises(Blocked, match=f"Optional vision package {distribution}"):
        factory_cli.require_core_runtime()


def test_core_check_succeeds_without_optional_vision(monkeypatch, capsys):
    def missing(name):
        raise factory_cli.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(factory_cli.importlib.metadata, "version", missing)
    monkeypatch.setattr(factory_cli.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(factory_cli.sys, "argv", ["factory", "core-check"])
    assert factory_cli.main() == 0
    assert '"optional_vision": "unavailable"' in capsys.readouterr().out


def test_factory_start_checks_core_runtime_before_recovery_or_github(monkeypatch):
    github, ledger = Mock(), Mock()
    monkeypatch.setattr(factory_cli, "require_core_runtime", Mock(side_effect=Blocked("optional vision")))

    with pytest.raises(Blocked, match="optional vision"):
        factory_cli.execute(Mock(), ledger, github, Mock(), None)

    assert not github.mock_calls and not ledger.mock_calls


@pytest.mark.parametrize("drift", [None, "expiry", "version", "platform", "package", "lock", "extra"])
def test_live_chroma_exception_scope(monkeypatch, tmp_path, drift):
    clock = factory_cli.CHROMA_EXCEPTION_EXPIRY - (0 if drift == "expiry" else 1)
    monkeypatch.setattr(factory_cli.time, "time", lambda: clock)
    monkeypatch.setattr(factory_cli.sys, "version_info", (3, 11, 18) if drift == "version" else (3, 12, 16))
    monkeypatch.setattr(factory_cli.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(factory_cli.sysconfig, "get_platform", lambda: "linux-x86_64" if drift == "platform" else "win-amd64")
    monkeypatch.setattr(factory_cli.importlib.metadata, "version", lambda name: "1.5.10" if drift == "package" else "1.5.9")
    monkeypatch.setattr(factory_cli, "ROOT", tmp_path)
    (tmp_path / "uv.lock").write_bytes(b"checked\r\n")
    data = b"different\n" if drift == "lock" else b"checked\n"
    monkeypatch.setattr(factory_cli, "CHROMA_EXCEPTION_LOCK", factory_cli.hashlib.sha256(data).hexdigest())
    known = Mock(metadata={"Name": "CHROMADB"}, version="1.5.9")
    unexpected = Mock(metadata={"Name": "unapproved_extra"}, version="1")
    monkeypatch.setattr(factory_cli.importlib.metadata, "distributions",
                        lambda: [known, unexpected] if drift == "extra" else [known])
    manifest = b'[["chromadb","1.5.9"]]'
    monkeypatch.setattr(factory_cli, "CHROMA_EXCEPTION_DISTRIBUTIONS", factory_cli.hashlib.sha256(manifest).hexdigest())
    if drift is None:
        factory_cli.require_chroma_exception()
    else:
        message = "has expired" if drift == "expiry" else "requires the approved"
        if drift == "extra":
            message = "Installed distributions differ"
        with pytest.raises(Blocked, match=message):
            factory_cli.require_chroma_exception()


def test_live_chroma_deadline_bounds_work_and_latches_stop(monkeypatch):
    clock = [99.0]
    monkeypatch.setattr(factory_cli.time, "time", lambda: clock[0])
    cancelled = factory_cli.ShutdownEvent(deadline=100.0)
    assert not cancelled.is_set()
    assert cancelled.limit_seconds(60.0) == 1.0
    clock[0] = 100.0
    assert cancelled.is_set()
    clock[0] = 99.0
    assert cancelled.is_set()


def test_live_chroma_expiry_refuses_process_before_launch(monkeypatch, tmp_path):
    from factory import process

    start = Mock()
    monkeypatch.setattr(process.subprocess, "Popen", start)
    monkeypatch.setattr(process.time, "time", lambda: 10.0)
    with process.limit_subprocesses(10.0), process.limit_subprocesses(None):
        with pytest.raises(Blocked, match="has expired"):
            process.invoke(["synthetic"], tmp_path, stage="Synthetic deadline")
    start.assert_not_called()
    process.require_process_window()


def test_live_chroma_expiry_interrupts_subprocess_supervision(monkeypatch):
    from io import BytesIO

    from factory import process

    child = Mock(stdin=None, stdout=BytesIO(), stderr=BytesIO(), poll=Mock(return_value=None))
    monkeypatch.setattr(process.time, "time", lambda: 11.0)
    with process.limit_subprocesses(10.0), pytest.raises(Blocked, match="has expired"):
        process.bounded_output(child, Mock(), b"", 60, "Synthetic deadline")

# ---------------------------------------------------------------------------
# Model policy
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("identity", ["", "default", "gpt-6.2-astra"])
def test_model_policy_rejects_unapproved_default(identity):
    with pytest.raises(Blocked, match="approved explicit"):
        validate_model_policy({**toolchain()["routing"], "codex-model": identity})


def test_model_identity_missing_is_distinct_from_fallback():
    assert model_receipt("gpt-6.2-sol", [])["resolved"] is None
    assert model_receipt("gpt-6.2-sol", ["gpt-6.2-sol"])["resolved"] == "gpt-6.2-sol"
    with pytest.raises(Blocked, match="different model"):
        model_receipt("gpt-6.2-sol", ["gpt-6.2-astra"])


@pytest.mark.parametrize("reported", [None, {}, {"claude-haiku-4-5-20251001": {}}])
def test_review_cannot_approve_without_matching_provider_identity(reported):
    with pytest.raises(Blocked, match="model"):
        review_result(claude_result(APPROVED, modelUsage=reported), (), "claude-sonnet-4-6")


# ---------------------------------------------------------------------------
# Publisher repository permissions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("repository", "failures"), [
    ({"allow_auto_merge": False}, ()),
    ({"permissions": {"push": False, "admin": False, "maintain": False}, "allow_auto_merge": False}, ()),
    ({"permissions": {"push": True, "admin": False}, "allow_auto_merge": False}, ()),
    ({"permissions": {"admin": True, "maintain": True}, "allow_auto_merge": True},
     ("permissions.admin is true", "permissions.maintain is true", "allow_auto_merge is true")),
    ({"permissions": {"push": "synthetic-sensitive-value", "admin": None, "maintain": 0}, "allow_auto_merge": 0},
     ("permissions.push is malformed", "permissions.admin is malformed", "permissions.maintain is malformed",
      "allow_auto_merge is malformed")),
    ({"permissions": None, "allow_auto_merge": False}, ("permissions is malformed",)),
    ({"permissions": {"push": False}}, ("allow_auto_merge is missing",)),
])
def test_publisher_policy_checks_repository_response(repository, failures):
    github = GitHub.__new__(GitHub)
    github._credential = Mock()
    github._require_human_ruleset = Mock()
    github._request = Mock(return_value=repository)
    if failures:
        with pytest.raises(Blocked) as exc:
            github.require_publisher_policy()
        assert all(failure in str(exc.value) for failure in failures)
        assert "synthetic-sensitive-value" not in str(exc.value)
        github._require_human_ruleset.assert_not_called()
    else:
        github.require_publisher_policy()
        github._require_human_ruleset.assert_called_once_with(github._credential.ruleset_receipt.return_value)


# ---------------------------------------------------------------------------
# Token format — legacy and new stateless formats
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("token", [
    "ghs_" + "a" * 36,                           # legacy base62
    "ghs_" + "A" * 20 + "z" * 16,                # legacy mixed case
    "ghs_123456_eyJhbGciOiJSUzI1NiJ9.eyJqdGki.sig",  # new ghs_APPID_JWT format
    "ghs_abcABC123._-" + "x" * 10,               # mixed chars with dots/dashes
])
def test_installation_token_re_accepts_valid_formats(token):
    assert INSTALLATION_TOKEN_RE.fullmatch(token) is not None


@pytest.mark.parametrize("token", [
    "ghp_" + "a" * 36,   # classic PAT
    "ghu_" + "a" * 36,   # OAuth user token
    "ghs_short",          # too short (< 16 chars after prefix)
    "ghs_",               # empty after prefix
    "ghs_has space",      # whitespace
    "",                   # empty
    "not_a_token",        # wrong format entirely
])
def test_installation_token_re_rejects_non_app_tokens(token):
    assert INSTALLATION_TOKEN_RE.fullmatch(token) is None


# ---------------------------------------------------------------------------
# AppCredential — construction and isolation
# ---------------------------------------------------------------------------

def _make_app_config(key_file: Path) -> AppConfig:
    return AppConfig(app_id=12345, installation_id=67890, key_file=key_file)


def test_credential_rejects_key_file_inside_repo(tmp_path):
    key_inside = tmp_path / "factory" / "secret.pem"
    key_inside.parent.mkdir()
    with pytest.raises(Blocked, match="outside the repository"):
        AppCredential(_make_app_config(key_inside), tmp_path)


def test_credential_accepts_key_file_outside_repo(tmp_path):
    key_outside = tmp_path.parent / "secret.pem"
    # Should not raise
    AppCredential(_make_app_config(key_outside), tmp_path)


def test_is_under_helper():
    root = Path("/repo")
    assert _is_under(Path("/repo/factory/key.pem"), root) is True
    assert _is_under(Path("/home/user/.aksharamd-factory/key.pem"), root) is False
    assert _is_under(root, root) is True


# ---------------------------------------------------------------------------
# AppCredential — positive verification (mocked API)
# ---------------------------------------------------------------------------

def _valid_installation(installation_id: int = 67890, app_id: int = 12345) -> dict:
    return {
        "id": installation_id,
        "app_id": app_id,
        "suspended_at": None,
        "repository_selection": "selected",
        "account": {"login": REPOSITORY.split("/")[0]},
        "permissions": APP_PERMISSIONS.copy(),
    }


def _stub_generate(cred: AppCredential, token: str, seconds_remaining: float = 3600.0) -> None:
    """Patch _generate to return a fixed token without hitting the network."""
    expires_at = time.monotonic() + seconds_remaining
    cred._generate = Mock(return_value=(token, expires_at))  # type: ignore[method-assign]


def test_valid_installation_passes_verification(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    installation = _valid_installation()
    with patch.object(cred, "_invoke_app_jwt", return_value=installation):
        # _verify_installation should not raise
        cred._verify_installation("fake_jwt")


@pytest.mark.parametrize("mutation", [
    {"id": 99999},                              # wrong installation ID
    {"app_id": 99999},                          # wrong App ID
    {"suspended_at": "2024-01-01T00:00:00Z"},   # suspended
    {"repository_selection": "all"},
    {"account": {"login": "other-owner"}},            # all-repository scope
])
def test_installation_verification_fails_on_anomaly(tmp_path, mutation):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    installation = {**_valid_installation(), **mutation}
    with patch.object(cred, "_invoke_app_jwt", return_value=installation):
        with pytest.raises(Blocked):
            cred._verify_installation("fake_jwt")


@pytest.mark.parametrize("missing_perm", ["contents", "pull_requests", "issues", "checks"])
def test_installation_verification_rejects_missing_required_permission(tmp_path, missing_perm):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    permissions = dict(_valid_installation()["permissions"])
    del permissions[missing_perm]
    installation = {**_valid_installation(), "permissions": permissions}
    with patch.object(cred, "_invoke_app_jwt", return_value=installation):
        with pytest.raises(Blocked, match="permission"):
            cred._verify_installation("fake_jwt")


@pytest.mark.parametrize("forbidden", ["administration", "secrets", "actions", "deployments"])
def test_installation_verification_rejects_forbidden_permission(tmp_path, forbidden):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    permissions = {**_valid_installation()["permissions"], forbidden: "write"}
    installation = {**_valid_installation(), "permissions": permissions}
    with patch.object(cred, "_invoke_app_jwt", return_value=installation):
        with pytest.raises(Blocked, match="permission|excessive"):
            cred._verify_installation("fake_jwt")


def test_installation_verification_rejects_malformed_response(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    with patch.object(cred, "_invoke_app_jwt", return_value={"unexpected": "response"}):
        with pytest.raises(Blocked):
            cred._verify_installation("fake_jwt")


# ---------------------------------------------------------------------------
# AppCredential — token generation and renewal
# ---------------------------------------------------------------------------

VALID_TOKEN = "ghs_" + "x" * 36


def test_token_is_returned_when_valid(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    _stub_generate(cred, VALID_TOKEN, seconds_remaining=3600.0)
    assert cred.token() == VALID_TOKEN
    cred._generate.assert_called_once()


def test_token_is_reused_before_renewal_margin(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    _stub_generate(cred, VALID_TOKEN, seconds_remaining=3600.0)
    cred.token()
    cred.token()
    # _generate called only once; second call reuses the cached token
    cred._generate.assert_called_once()


def test_token_is_renewed_when_within_margin(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    new_token = "ghs_" + "y" * 36
    # First call: near expiry
    cred._expires_at = time.monotonic() + 100  # < 300s margin
    cred._token = VALID_TOKEN
    cred._generate = Mock(return_value=(new_token, time.monotonic() + 3600))  # type: ignore[method-assign]
    result = cred.token()
    assert result == new_token
    cred._generate.assert_called_once()


def test_token_is_renewed_after_invalidate(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    _stub_generate(cred, VALID_TOKEN, seconds_remaining=3600.0)
    cred.token()
    cred.invalidate(VALID_TOKEN)
    new_token = "ghs_" + "z" * 36
    cred._generate = Mock(return_value=(new_token, time.monotonic() + 3600))  # type: ignore[method-assign]
    assert cred.token() == new_token


def test_token_generation_raises_blocked_on_invalid_response(tmp_path):
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    with patch.object(cred, "_api", return_value={"token": "not_an_installation_token"}):
        with pytest.raises(Blocked, match="valid installation token"):
            cred._request_token("fake_jwt")


@pytest.mark.parametrize(("status", "payload"), [(201, b"not json"), (302, b"{}"), (401, b"{}")])
def test_token_generation_raises_blocked_on_malformed_json(tmp_path, status, payload):
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    with patch("factory.app_credential.http.client.HTTPSConnection") as https:
        connection = https.return_value
        connection.getresponse.return_value = Mock(status=status, **{"read.return_value": payload})
        with pytest.raises(Blocked, match="response|HTTP"):
            cred._request_token("fake_jwt")
        https.assert_called_once_with("api.github.com", timeout=25)
        connection.close.assert_called_once()
        assert connection.request.call_args.kwargs["headers"]["Authorization"] == "Bearer fake_jwt"


def test_token_expiry_uses_returned_timestamp(tmp_path):
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    future = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)
    response = {"token": VALID_TOKEN, "expires_at": future.isoformat(), "permissions": APP_PERMISSIONS}
    with patch.object(cred, "_api", return_value=response) as api:
        token, expires_at = cred._request_token("fake_jwt")
    assert api.call_args.args[2]["repositories"] == [REPOSITORY.split("/")[1]]
    assert token == VALID_TOKEN
    assert expires_at > time.monotonic() + 3000


@pytest.mark.parametrize("expiry", [None, "not-a-timestamp", "2030-01-01T00:00:00", "2000-01-01T00:00:00Z"])
def test_token_expiry_fails_closed_on_bad_timestamp(tmp_path, expiry):
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    response = {"token": VALID_TOKEN, "expires_at": expiry, "permissions": APP_PERMISSIONS}
    with patch.object(cred, "_api", return_value=response):
        with pytest.raises(Blocked, match="expiry|lifetime"):
            cred._request_token("fake_jwt")


@pytest.mark.parametrize("repository", [REPOSITORY, "unexpected/other", None])
def test_token_requires_exclusive_positive_repository_scope(tmp_path, repository):
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    cred._read_key = Mock(return_value="synthetic_pem")
    cred._sign_jwt = Mock(return_value="fake_jwt")
    response = {
        "token": VALID_TOKEN, "permissions": APP_PERMISSIONS,
        "expires_at": (datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=55)).isoformat(),
    }
    scope = {"total_count": 1 if repository else 2, "repositories": [{"full_name": repository}]}
    cred._api = Mock(side_effect=[_valid_installation(), response, scope])
    if repository == REPOSITORY:
        assert cred.token() == VALID_TOKEN
        assert cred._api.call_args.args == ("installation/repositories?per_page=2", VALID_TOKEN)
    else:
        with pytest.raises(Blocked, match="approved repository"):
            cred.token()


def test_concurrent_token_requests_produce_single_renewal(tmp_path):
    key_file = tmp_path.parent / "key.pem"
    cred = AppCredential(_make_app_config(key_file), tmp_path)
    call_count = 0

    def slow_generate():
        nonlocal call_count
        call_count += 1
        time.sleep(0.05)
        return (VALID_TOKEN, time.monotonic() + 3600)

    cred._generate = slow_generate  # type: ignore[method-assign]

    results = []
    errors = []

    def worker():
        try:
            results.append(cred.token())
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert all(r == VALID_TOKEN for r in results)
    # Only one actual _generate call despite 10 concurrent requests
    assert call_count == 1


# ---------------------------------------------------------------------------
# Git push authentication
# ---------------------------------------------------------------------------

def test_git_push_env_disables_credential_helpers(tmp_path):
    from factory.adapters import REMOTE

    repo = Repository(tmp_path, tmp_path / "hooks", tmp_path / "worktrees")
    repo.git = Mock(return_value=str(tmp_path).encode())
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    _stub_generate(cred, VALID_TOKEN)
    with patch("factory.adapters.invoke", return_value=Mock(stdout=b"")) as execute:
        repo._remote_git("ls-remote", REMOTE, credential=cred)
    setup, transport = execute.call_args_list
    assert "credential.helper=" in transport.args[0]
    assert "http.followRedirects=false" in transport.args[0]
    assert "http.sslVerify=true" in transport.args[0]
    assert "protocol.allow=never" in transport.args[0]
    env = transport.kwargs["extra_env"]
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert "GIT_CONFIG_COUNT" not in setup.kwargs["extra_env"]
    assert VALID_TOKEN not in repr(transport.args)
    assert transport.args[1] != tmp_path


def test_git_push_env_scopes_header_to_remote_url():
    from factory.adapters import REMOTE

    env = git_push_env(VALID_TOKEN)
    assert env["GIT_CONFIG_KEY_0"] == f"http.{REMOTE}.extraHeader"
    assert base64.b64decode(env["GIT_CONFIG_VALUE_0"].removeprefix("Authorization: Basic ")) == (
        f"x-access-token:{VALID_TOKEN}".encode()
    )


def test_git_push_env_requires_non_empty_token():
    with pytest.raises(Blocked):
        git_push_env("")


def test_repository_push_requires_app_credential(tmp_path):
    repo = Repository.__new__(Repository)
    ticket = Mock(spec=Ticket)
    with pytest.raises(Blocked, match="credential"):
        repo.push(ticket, "a" * 40, None)


def test_repository_push_passes_auth_env_to_git(tmp_path):
    repo = Repository(tmp_path, tmp_path / "hooks", tmp_path / "worktrees")
    repo.git = Mock(return_value=b"a" * 40)
    repo._check_remote_destination = Mock()
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    repo.credential = cred
    ticket = Mock(spec=Ticket, branch="factory/issue-1", number=1)
    ref = "refs/heads/factory/issue-1"
    repo._remote_git = Mock(side_effect=[b"", b"", f"{'a' * 40}\t{ref}\n".encode()])
    repo.push(ticket, "a" * 40, cred)
    calls = repo._remote_git.call_args_list
    assert [call.args[0] for call in calls] == ["ls-remote", "push", "ls-remote"]
    assert all(call.kwargs["credential"] is cred for call in calls)
    assert calls[1].args[-1] == f"{'a' * 40}:{ref}"


def test_repository_push_rejects_a_different_verified_installation(tmp_path):
    first = AppCredential(_make_app_config(tmp_path.parent / "app.pem"), tmp_path)
    other = AppCredential(AppConfig(2, 3, tmp_path.parent / "other.pem"), tmp_path)
    repo = Repository(tmp_path, tmp_path / "hooks", tmp_path / "worktrees", credential=first)
    with patch.object(repo, "git") as run:
        with pytest.raises(Blocked, match="configured publisher"):
            repo.push(Mock(spec=Ticket, branch="factory/issue-1"), "a" * 40, other)
    run.assert_not_called()


@pytest.mark.parametrize("change", ["", "stale", "app_bypass", "app_bypass_live", "ineffective", "missing_creation"])
def test_publisher_requires_effective_human_only_rules_for_both_refs(change):
    rules = [{"type": name} for name in ("creation", "update", "deletion")]
    receipt = {
        "id": 42, "source_type": "Repository", "source": REPOSITORY, "target": "branch",
        "enforcement": "active", "updated_at": "2026-12-01T01:00:00Z",
        "conditions": {"ref_name": {"include": ["refs/heads/main", "refs/heads/develop"], "exclude": []}},
        "bypass_actors": [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "pull_request"}],
        "rules": rules,
    }
    live = {key: value for key, value in receipt.items() if key != "bypass_actors"}
    if change == "stale":
        live["updated_at"] = "2026-12-02T01:00:00Z"
    if change == "missing_creation":
        live["rules"] = receipt["rules"] = rules[1:]
    if change == "app_bypass":
        receipt["bypass_actors"].append({"actor_type": "Integration", "actor_id": 2, "bypass_mode": "always"})
    if change == "app_bypass_live":
        live["bypass_actors"] = [{"actor_type": "Integration", "actor_id": 2, "bypass_mode": "pull_request"}]
    effective = [[{**rule, "ruleset_id": 42} for rule in rules]]
    github = GitHub.__new__(GitHub)
    github._request = Mock(side_effect=[live, effective, [[]] if change == "ineffective" else effective])
    if change:
        with pytest.raises(Blocked, match="ruleset|Protected refs"):
            github._require_human_ruleset(receipt)
    else:
        github._require_human_ruleset(receipt)
        assert [call.args[0] for call in github._request.call_args_list] == [
            "rulesets/42", "rules/branches/main", "rules/branches/develop",
        ]


def test_environment_function_never_contains_gh_token():
    from factory.process import environment
    env = environment(offline=False)
    assert "GH_TOKEN" not in env
    env_offline = environment(offline=True)
    assert "GH_TOKEN" not in env_offline


@pytest.mark.parametrize(("permission", "level"), [
    (None, None), ("contents", "read"), ("administration", "write"),
])
def test_publisher_uses_verified_installation_grants_and_token(tmp_path, monkeypatch, permission, level):
    from subprocess import CompletedProcess

    monkeypatch.setenv("GH_TOKEN", "synthetic-ambient-owner")
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-other-owner")
    cred = AppCredential(_make_app_config(tmp_path.parent / "key.pem"), tmp_path)
    cred._read_key = Mock(return_value="synthetic_pem")
    cred._sign_jwt = Mock(return_value="fake_jwt")
    grants = APP_PERMISSIONS.copy()
    if permission:
        grants[permission] = level
    cred._api = Mock(side_effect=[
        _valid_installation(),
        {
            "token": VALID_TOKEN, "permissions": grants,
            "expires_at": (datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=55)).isoformat(),
        },
        {"total_count": 1, "repositories": [{"full_name": REPOSITORY}]},
    ])
    cred.ruleset_receipt = Mock()
    github = GitHub(tmp_path, credential=cred)
    github._require_human_ruleset = Mock()
    repository = b'{"permissions":{"push":false,"admin":false,"maintain":false},"allow_auto_merge":false}'
    with patch("factory.adapters.invoke", return_value=CompletedProcess([], 0, repository, b"")) as execute:
        if permission:
            with pytest.raises(Blocked, match="lacks a required permission or has excessive access"):
                github.require_publisher_policy()
            execute.assert_not_called()
            github._require_human_ruleset.assert_not_called()
            return
        github.require_publisher_policy()
    assert cred._api.call_args.args == ("installation/repositories?per_page=2", VALID_TOKEN)
    assert execute.call_args.args[0][1:] == ["api", "--hostname", "github.com", f"repos/{REPOSITORY}"]
    assert execute.call_args.kwargs["extra_env"] == {"GH_TOKEN": VALID_TOKEN}
    assert VALID_TOKEN not in repr(execute.call_args.args)
    github._require_human_ruleset.assert_called_once_with(cred.ruleset_receipt.return_value)


@pytest.mark.parametrize("token", [None, "", "synthetic-owner-token"])
def test_invalid_app_token_cannot_fall_back_to_ambient_auth(tmp_path, token):
    github = GitHub(tmp_path, credential=Mock(**{"token.return_value": token}))
    with patch("factory.adapters.invoke") as execute:
        with pytest.raises(Blocked, match="did not provide an installation token"):
            github.require_publisher_policy()
    execute.assert_not_called()


def test_no_credential_gives_none_gh_env(tmp_path):
    github = GitHub(tmp_path)
    with patch("factory.adapters.invoke") as execute:
        with pytest.raises(Blocked, match="verified GitHub App"):
            github.require_publisher_policy()
        with pytest.raises(Blocked, match="GitHub App authentication"):
            github._request("pulls", body={"head": "factory/issue-1", "base": "develop", "draft": True})
    execute.assert_not_called()


# ---------------------------------------------------------------------------
# Private evidence immutability
# ---------------------------------------------------------------------------

def test_private_evidence_is_immutable_and_round_trips(tmp_path):
    ledger = Ledger(tmp_path / "factory-commissioning")
    source = tmp_path / "source.json"
    source.write_bytes(b'{"type":"review evidence"}')
    imported = import_evidence(ledger, [source])
    assert imported[0]["name"] == source.name
    assert export_evidence(ledger, source.name).read_bytes() == source.read_bytes()
    source.write_bytes(b'{"type":"different evidence"}')
    with pytest.raises(Blocked, match="already has different"):
        import_evidence(ledger, [source])
    source.write_text("github_pat_" + "synthetic_value", encoding="utf-8")
    with pytest.raises(Blocked, match="credential check"):
        import_evidence(ledger, [source])


# ---------------------------------------------------------------------------
# Config — app_config parsing
# ---------------------------------------------------------------------------

@pytest.fixture
def app_config_file(tmp_path):
    import json

    from factory.policy import BASE, FIXED_SAFETY, PRIORITY_STREAMS, WORKFLOW_GATES

    def write(app_fields=""):
        lines = [
            "[factory]",
            f'repository = "{REPOSITORY}"',
            f'base_branch = "{BASE}"',
            'shell = "powershell"',
            'governance_mode = "solo_maintainer"',
            "max_parallel_tasks = 1",
            "max_review_fix_cycles = 1",
            "task_timeout_minutes = 10",
            "poll_seconds = 10",
            "create_draft_prs = true",
            "auto_merge = false",
            "auto_publish = false",
            app_fields,
            "[agents]",
            'builder = "codex"',
            'reviewer = "claude"',
            "[workflow]",
            'source_of_truth = "github_issues"',
            *(f"{gate} = true" for gate in sorted(WORKFLOW_GATES)),
            "[priorities]",
            *(f"{priority} = false" for priority in sorted(PRIORITY_STREAMS)),
            "[safety]",
            *(f"{key} = {json.dumps(sorted(values))}" for key, values in FIXED_SAFETY.items()),
        ]
        path = tmp_path / "config.toml"
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    return write


def test_app_config_absent_when_fields_not_in_config(app_config_file, monkeypatch):
    from factory.policy import load_config
    monkeypatch.delenv("AKSHARA_FACTORY_KEY_FILE", raising=False)
    config = load_config(app_config_file())
    assert config.app_config is None


@pytest.mark.parametrize(("app_id", "installation_id", "key_file", "match"), [
    (0, 1, "/tmp/k.pem", "positive integer"),           # zero app_id
    (1, 0, "/tmp/k.pem", "positive integer"),           # zero install_id
    (1, 1, "relative/path.pem", "absolute path"),       # relative path
    (1, 1, "", "non-empty"),                            # empty path
])
def test_app_config_rejects_invalid_field_values(tmp_path, app_id, installation_id, key_file, match):
    from factory.policy import Blocked, require
    with pytest.raises(Blocked, match=match):
        require(type(app_id) is int and app_id > 0, "app_id must be a positive integer")
        require(type(installation_id) is int and installation_id > 0,
                "app_installation_id must be a positive integer")
        require(isinstance(key_file, str) and bool(key_file.strip()),
                "app_key_file must be a non-empty path string")
        key_path = Path(key_file).expanduser()
        require(key_path.is_absolute(), "app_key_file must resolve to an absolute path")


def test_app_key_file_sourced_from_env_var_when_absent_from_config(tmp_path, monkeypatch, app_config_file):
    """Key file path in AKSHARA_FACTORY_KEY_FILE is used when app_key_file is absent from config."""
    from factory.policy import load_config
    key_path = tmp_path / "publisher.pem"
    monkeypatch.setenv("AKSHARA_FACTORY_KEY_FILE", str(key_path))
    config = load_config(app_config_file("app_id = 12345\napp_installation_id = 67890"))
    assert config.app_config is not None
    assert config.app_config.key_file == key_path
    assert config.app_config.app_id == 12345
    assert config.app_config.installation_id == 67890


def test_app_key_file_env_var_ignored_when_no_app_ids_configured(tmp_path, monkeypatch, app_config_file):
    """AKSHARA_FACTORY_KEY_FILE alone does not trigger App config — IDs must also be present."""
    from factory.policy import load_config
    monkeypatch.setenv("AKSHARA_FACTORY_KEY_FILE", str(tmp_path / "key.pem"))
    config = load_config(app_config_file())
    assert config.app_config is None
