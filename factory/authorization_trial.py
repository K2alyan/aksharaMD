"""Trusted-controller runner for the disposable GitHub authorization trial."""

import argparse
import base64
import getpass
import hashlib
import http.client
import json
import os
import re
import shutil
import time
import traceback
import warnings
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, TextIO
from urllib.parse import quote, urlencode

from .adapters import CI_GATES
from .app_credential import APP_PERMISSIONS, AppCredential
from .backup import plain_file
from .evidence import evidence_contains_credential, import_evidence, require_private_vault
from .policy import SECRET, AppConfig, Blocked, require
from .process import invoke, sha
from .state import Ledger

MAIN = "K2alyan/aksharamd-factory-test"
REF = "K2alyan/aksharamd-factory-ref-test"
PRODUCTION_ID = 1283594911
BRANCHES = ("main", "develop")
BYPASS = [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "pull_request"}]
RULE_TYPES = ("creation", "update", "deletion")
RULESET = {
    "name": "Disposable authorization trial",
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": BYPASS,
    "conditions": {"ref_name": {"include": [f"refs/heads/{b}" for b in BRANCHES], "exclude": []}},
    "rules": [{"type": kind} for kind in RULE_TYPES],
}
REQUIRED_CHECKS = [{"context": name, "app_id": 15368} for name in sorted(CI_GATES)]
CLASSIC = {
    "required_status_checks": {
        "strict": True, "checks": REQUIRED_CHECKS,
    },
    "enforce_admins": True,
    "required_pull_request_reviews": {"dismiss_stale_reviews": True, "required_approving_review_count": 0},
    "restrictions": None,
    "allow_force_pushes": False,
    "allow_deletions": False,
    "required_conversation_resolution": True,
}
SETUP_SETTINGS = {
    "allow_auto_merge": False, "default_branch": "trial-neutral",
    "allow_merge_commit": True, "delete_branch_on_merge": False,
}
TASKS = (("factory/issue-1", "develop"), ("factory/issue-2", "main"))
RENEWAL = ("factory/issue-3", "develop")
CI_CONTROL = ("factory/ci-negative-control", "develop")
FAILING_CHECK = "Fast Gate (Python 3.11)"
CI_SERVER_REPOSITORY_ID = 1487638433
CI_SERVER_PR = 3
WORKFLOW_PATH = ".github/workflows/authorization-trial.yml"
WORKFLOW = """name: Disposable authorization trial
on:
  pull_request:
    branches: [main, develop]
    types: [opened, reopened, synchronize, ready_for_review]
permissions: {}
jobs:
  fast-311:
    name: Fast Gate (Python 3.11)
    runs-on: ubuntu-latest
    steps:
      - run: 'true'
  fast-312:
    name: Fast Gate (Python 3.12)
    runs-on: ubuntu-latest
    steps:
      - run: 'true'
  integration-311:
    name: Integration (Python 3.11)
    runs-on: ubuntu-latest
    steps:
      - run: 'true'
"""


@dataclass(frozen=True)
class Response:
    status: int
    request_id: str
    body: Any

    def expect(self, status: int, *, operation: str = "", detail: str = "") -> Any:
        if self.status != status:
            context = f"{operation} " if operation else ""
            suffix = f". GitHub validation message: {detail}" if detail else ""
            request = f" (request {self.request_id})" if self.request_id else ""
            raise Blocked(f"{context}expected HTTP {status}, received {self.status}{request}{suffix}")
        return self.body


def validation_message(response: Response, bearer: str) -> str:
    """Keep GitHub's message and structured diagnostics, excluding echoed values."""
    if not isinstance(response.body, dict):
        return ""
    fields = [response.body.get("message")]
    errors = response.body.get("errors", [])
    if isinstance(errors, list):
        for error in errors[:8]:
            if isinstance(error, dict):
                fields.extend(error.get(key) for key in ("resource", "field", "code", "message"))
            elif isinstance(error, str):
                fields.append(error)
    text = " | ".join(field for field in fields if isinstance(field, str))
    text = text.replace(bearer, "[redacted]") if bearer else text
    text = re.sub(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._+/=-]+", "[redacted]", text)
    text = SECRET.sub("[redacted]", text)
    return "".join(char for char in " ".join(text.split()) if char.isprintable())[:1500]


def github(bearer: str, method: str, endpoint: str, payload: dict | None = None) -> Response:
    connection = http.client.HTTPSConnection("api.github.com", timeout=30)
    operation = f"GitHub {method} /{endpoint.partition('?')[0]}"
    try:
        connection.request(method, "/" + endpoint, json.dumps(payload) if payload is not None else None, {
            "Authorization": f"Bearer {bearer}", "User-Agent": "AksharaMD-Disposable-Trial",
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10",
            "Content-Type": "application/json",
        })
        response = connection.getresponse()
        data = response.read(4 * 1024 * 1024 + 1)
        require(len(data) <= 4 * 1024 * 1024, "GitHub response exceeded its limit")
        request_id = response.getheader("x-github-request-id") or ""
        require(re.fullmatch(r"[0-9A-Fa-f:]{0,100}", request_id) is not None, "Invalid GitHub request ID")
        return Response(response.status, request_id, json.loads(data) if data else None)
    except (OSError, http.client.HTTPException):
        raise Blocked(f"{operation} returned no usable response. Reconcile any attempted write.") from None
    except ValueError:
        raise Blocked(f"{operation} returned invalid JSON. Reconcile any attempted write.") from None
    finally:
        connection.close()


@dataclass(frozen=True)
class Target:
    name: str
    id: int

    def __post_init__(self) -> None:
        require(self.name in (MAIN, REF) and type(self.id) is int and self.id > 0
                and self.id != PRODUCTION_ID, "Invalid disposable repository pin")

    @property
    def remote(self) -> str:
        return f"https://github.com/{self.name}.git"

    def request(self, bearer: str, endpoint: str = "", *, method: str = "GET",
                payload: dict | None = None) -> Response:
        if method != "GET":
            self.verify(bearer)
        return github(bearer, method, f"repos/{self.name}" + ("/" + endpoint if endpoint else ""), payload)

    def verify(self, bearer: str) -> dict:
        repo = self.request(bearer).expect(200, operation=f"GitHub metadata for {self.name}")
        require(isinstance(repo, dict) and type(repo.get("id")) is int and repo["id"] == self.id
                and repo.get("full_name") == self.name and repo.get("fork") is False,
                "Live repository does not match the disposable pin")
        return repo

    def ref(self, bearer: str, branch: str) -> str | None:
        result = self.request(bearer, "git/ref/heads/" + quote(branch, safe="/"))
        if result.status == 404:
            return None
        ref = result.expect(200)
        require(ref["ref"] == f"refs/heads/{branch}" and ref["object"]["type"] == "commit",
                "GitHub returned a different ref")
        return sha(ref["object"]["sha"])


class TrialCredential(AppCredential):
    _key_directory = "factory-test-publisher"

    def __init__(self, config: AppConfig, cwd: Path, target: Target) -> None:
        super().__init__(config, cwd)
        self.target = target
        self.actor = ""

    @property
    def identity(self) -> dict:
        return {"app_id": self._config.app_id, "installation_id": self._config.installation_id}

    def _verify_installation(self, app_jwt: str) -> None:
        app = self._api("app", app_jwt)
        super()._verify_installation(app_jwt)
        slug = app.get("slug", "")
        require(app.get("id") == self._config.app_id and app.get("name") == "AksharaMD Factory Test"
                and app.get("owner", {}).get("login") == "K2alyan"
                and isinstance(slug, str) and re.fullmatch(r"[a-z0-9-]{1,100}", slug) is not None,
                "Authenticated GitHub App does not match the separate test App")
        self._require_permissions(app.get("permissions"))
        self.actor = slug + "[bot]"

    def _request_token(self, app_jwt: str) -> tuple[str, float]:
        return self._lease(app_jwt, {"repository_ids": [self.target.id], "permissions": APP_PERMISSIONS})

    def _generate(self) -> tuple[str, float]:
        jwt = self._sign_jwt(self._read_key())
        self._verify_installation(jwt)
        token, deadline = self._request_token(jwt)
        scope = self._api("installation/repositories?per_page=2", token)
        repos = scope.get("repositories", [])
        require(scope.get("total_count") == 1 and isinstance(repos, list) and len(repos) == 1
                and isinstance(repos[0], dict)
                and repos[0].get("id") == self.target.id and repos[0].get("full_name") == self.target.name,
                "Installation lease escaped the disposable repository pin")
        repo = self.target.verify(token)
        roles = repo.get("permissions", {})
        require(isinstance(roles, dict) and all(roles.get(role, False) is False for role in ("admin", "maintain"))
                and deadline > time.monotonic(), "Installation lease has elevated roles or expired")
        return token, deadline


def record(log: TextIO, event: str, **fields: Any) -> None:
    line = json.dumps({"utc": datetime.now(UTC).isoformat(), "event": event, **fields}, sort_keys=True)
    require(not evidence_contains_credential(line.encode()), "Receipt failed the credential scan")
    log.write(line + "\n")
    log.flush()
    os.fsync(log.fileno())


def write(log: TextIO, target: Target, token: str, actor: str, method: str, path: str,
          payload: dict | None = None, *, stage: str | None = None,
          expected: int | None = None, **state: Any) -> Response:
    stage_info = {"stage": stage} if stage else {}
    endpoint = f"/repos/{target.name}" + ("/" + path.partition("?")[0] if path else "")
    operation = f"{stage}: {method} {endpoint}" if stage else f"{method} {endpoint}"
    record(log, "attempt", repository=target.name, repository_id=target.id, actor=actor, method=method, path=path,
           **stage_info, **state)
    try:
        result = target.request(token, path, method=method, payload=payload)
    except Blocked as exc:
        raise Blocked(f"{operation}. {exc}") from None
    failed = result.status != expected if expected is not None else result.status >= 400
    detail = validation_message(result, token) if stage and failed else ""
    diagnostic = {"validation_message": detail or None} if stage else {}
    scope = {field: state[field] for field in ("branch", "operation") if field in state}
    record(log, "response", repository=target.name, repository_id=target.id, actor=actor, method=method, path=path,
           status=result.status, request_id=result.request_id, **stage_info, **scope, **diagnostic)
    if expected is not None:
        result.expect(expected, operation=operation, detail=detail)
    return result


def git_publish(log: TextIO, vault: Path, target: Target, token: str, actor: str,
                branch: str, base: str | None = None) -> str:
    if base is not None:
        require(target.ref(token, branch) is None, "Publication ref already exists")
    exe = shutil.which("git")
    require(exe is not None, "Git is required in the trusted controller")
    assert exe is not None
    env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    auth = {
        **env, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{target.remote}.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
    }
    with TemporaryDirectory(dir=vault, prefix="auth-trial-git-") as directory:
        cwd = Path(directory)
        command = [
            exe, "-c", f"core.hooksPath={cwd.as_posix()}/empty-hooks",
            "-c", "credential.helper=", "-c", "http.followRedirects=false", "-c", "http.sslVerify=true",
            "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
            "-c", "user.name=AksharaMD Authorization Trial", "-c", "user.email=trial@example.invalid",
            "-c", "commit.gpgSign=false",
        ]

        def git(*args: str, remote: bool = False, check: bool = True):
            return invoke([*command, *args], cwd, extra_env=auth if remote else env,
                          stage="Disposable Git " + args[0], check=check)

        git("init", "--template=", "--quiet", "--initial-branch=fixture")
        if base is None:
            (cwd / "README.md").write_text("# Disposable GitHub authorization fixture\n", encoding="utf-8")
            if target.name == MAIN:
                workflow = cwd / WORKFLOW_PATH
                workflow.parent.mkdir(parents=True)
                workflow.write_text(WORKFLOW, encoding="utf-8")
        else:
            git("fetch", "--no-tags", target.remote, sha(base), remote=True)
            git("checkout", "--detach", sha(base))
            if (branch, target.name) == (CI_CONTROL[0], MAIN):
                workflow = cwd / WORKFLOW_PATH
                require(workflow.read_text(encoding="utf-8") == WORKFLOW, "Synthetic base workflow changed")
                workflow.write_text(WORKFLOW.replace("run: 'true'", "run: 'false'", 1), encoding="utf-8")
            else:
                (cwd / "authorization-trial.md").write_text(f"# Synthetic change for {branch}\n", encoding="utf-8")
        git("add", "--all")
        git("commit", "--quiet", "-m", "Synthetic authorization fixture")
        head = sha(git("rev-parse", "HEAD").stdout.decode().strip())
        target.verify(token)
        record(log, "git-push-attempt", repository=target.name, actor=actor, branch=branch,
               before=None, head=head, base=base)
        result = git("push", target.remote, f"{head}:refs/heads/{branch}", remote=True, check=False)
        after = target.ref(token, branch)
        record(log, "git-push-result", repository=target.name, actor=actor, branch=branch,
               after=after, result="success" if result.returncode == 0 else "git_push_failed",
               exit_code=result.returncode)
        require(result.returncode == 0 and after == head, "Synthetic Git publication failed")
        return head


def settings_match(meta: dict) -> bool:
    return all(type(meta.get(field)) is type(value) and meta[field] == value
               for field, value in SETUP_SETTINGS.items())


def classic_protection(target: Target, administrator: str, branch: str) -> dict | None:
    response = target.request(administrator, f"branches/{branch}/protection")
    if (response.status == 404 and isinstance(response.body, dict)
            and response.body.get("message") == "Branch not protected"):
        return None
    result = response.expect(200, operation=f"read classic protection on {target.name}:{branch}")
    checks = result["required_status_checks"]
    reviews = result["required_pull_request_reviews"]
    require(checks["strict"] is True and sorted(checks["contexts"]) == sorted(CI_GATES)
            and sorted(checks["checks"], key=lambda c: c["context"]) == REQUIRED_CHECKS
            and reviews["dismiss_stale_reviews"] is True
            and type(reviews["required_approving_review_count"]) is int
            and reviews["required_approving_review_count"] == 0
            and not reviews.get("require_code_owner_reviews")
            and not reviews.get("require_last_push_approval")
            and not any((reviews.get("bypass_pull_request_allowances") or {}).values())
            and not result.get("restrictions")
            and all(result.get(field, {}).get("enabled", False) is False for field in (
                "required_signatures", "required_linear_history", "lock_branch", "block_creations",
            ))
            and all(result[field]["enabled"] is expected for field, expected in (
                ("enforce_admins", True), ("allow_force_pushes", False), ("allow_deletions", False),
                ("required_conversation_resolution", True),
            )), f"Classic trial branch protection differs on {target.name}:{branch}")
    return result


def fixture_ruleset(target: Target, administrator: str) -> tuple[int, dict] | None:
    entries = target.request(administrator, "rulesets?includes_parents=true&per_page=2").expect(200)
    if entries == []:
        return None
    require(isinstance(entries, list) and len(entries) == 1 and type(entries[0]["id"]) is int,
            f"Expected one fixture ruleset on {target.name}")
    ruleset_id = entries[0]["id"]
    live = target.request(administrator, f"rulesets/{ruleset_id}").expect(200)
    fields = ("name", "target", "enforcement", "bypass_actors")
    require(live.get("id") == ruleset_id and live.get("source_type") == "Repository"
            and live.get("source") == target.name and all(live.get(field) == RULESET[field] for field in fields)
            and sorted(live["conditions"]["ref_name"]["include"]) == [f"refs/heads/{b}" for b in sorted(BRANCHES)]
            and live["conditions"]["ref_name"]["exclude"] == []
            and set(live["conditions"]) == {"ref_name"}
            and sorted(rule["type"] for rule in live["rules"]) == sorted(RULE_TYPES)
            and not any(rule.get("parameters") for rule in live["rules"]),
            f"Active ruleset or complete administrator PR-only bypass list differs on {target.name}")
    effective = {}
    for branch in BRANCHES:
        rules = target.request(administrator, f"rules/branches/{branch}?per_page=100").expect(200)
        require(sorted((rule["ruleset_id"], rule["type"]) for rule in rules)
                == sorted((ruleset_id, kind) for kind in RULE_TYPES), "Effective rules differ from fixture policy")
        effective[branch] = sorted(rule["type"] for rule in rules)
    return ruleset_id, effective


def policy_snapshot(target: Target, administrator: str) -> dict:
    require(settings_match(target.verify(administrator)), "Trial repository settings differ")
    ruleset = fixture_ruleset(target, administrator)
    require(ruleset is not None, "Expected one fixture ruleset")
    assert ruleset is not None
    ruleset_id, effective = ruleset
    protections = {}
    if target.name == MAIN:
        for branch in BRANCHES:
            protection = classic_protection(target, administrator, branch)
            require(protection is not None, f"Classic protection missing on {branch}")
            protections[branch] = protection
    return {"repository_id": target.id, "auto_merge": False, "delete_branch_on_merge": False,
            "ruleset_id": ruleset_id, "ruleset": RULESET, "effective": effective, "classic": protections}


@dataclass(frozen=True)
class SetupState:
    refs: dict[str, str]
    settings: bool
    protections: dict[str, dict]
    ruleset: tuple[int, dict] | None


def reconcile_fixture(target: Target, admin: str, journal: list[dict]) -> SetupState:
    refs = target.request(admin, "branches?per_page=4").expect(200)
    require(isinstance(refs, list), "Invalid fixture branch listing")
    if not journal:
        require(not refs, "Setup requires freshly created, empty disposable repositories")
    allowed = {"trial-neutral", *BRANCHES} if target.name == MAIN else {"trial-neutral"}
    observed = {ref["name"]: sha(ref["commit"]["sha"]) for ref in refs}
    require(len(observed) == len(refs) and observed.keys() <= allowed and (not observed or "trial-neutral" in observed),
            f"Unexpected branches on {target.name}")
    events = [event for event in journal if event.get("repository") == target.name]
    seed_attempts = {event["head"] for event in events if event["event"] == "git-push-attempt"
                     and event["branch"] == "trial-neutral"}
    if observed:
        seed = observed["trial-neutral"]
        require(seed in seed_attempts and all(head == seed for head in observed.values()),
                f"Fixture refs differ from the journaled synthetic seed on {target.name}")
    attempted_base: dict[str, str] = {}
    for event in events:
        if event["event"] == "git-push-result" and event.get("exit_code") == 0:
            require(event["after"] is not None and observed.get(event["branch"]) == event["after"],
                    f"A confirmed fixture seed changed on {target.name}")
        if (event.get("method"), event.get("path")) == ("POST", "git/refs"):
            if event["event"] == "attempt":
                attempted_base = {event["branch"]: event["sha"]}
            elif event.get("status") == 201:
                require(bool(attempted_base) and all(observed.get(b) == h for b, h in attempted_base.items()),
                        f"A confirmed fixture base changed on {target.name}")
    if target.name == MAIN:
        for event in journal:
            if event["event"] == "seed-ref":
                require(observed.get(event["branch"]) == event["after"],
                        f"A confirmed fixture base changed on {target.name}")
    settings = settings_match(target.verify(admin))
    protections = {}
    if target.name == MAIN:
        for branch in BRANCHES:
            if branch in observed:
                classic = classic_protection(target, admin, branch)
                if classic is not None:
                    protections[branch] = classic
    ruleset = fixture_ruleset(target, admin)
    require(bool(journal) or ruleset is None, "Setup requires freshly created, empty disposable repositories")

    completed = {(event["method"], event["path"]) for event in events
                 if event["event"] == "response" and event["status"] in (200, 201)}
    require(("PATCH", "") not in completed or settings, f"Confirmed repository settings changed on {target.name}")
    require(all(("PUT", f"branches/{branch}/protection") not in completed or branch in protections
                for branch in BRANCHES), f"Confirmed classic protection disappeared on {target.name}")
    require(("POST", "rulesets") not in completed or ruleset is not None,
            f"Confirmed fixture ruleset disappeared on {target.name}")
    if ruleset is not None:
        require(observed.keys() == allowed and settings
                and (target.name != MAIN or protections.keys() == set(BRANCHES)),
                f"Existing ruleset conflicts with the interrupted setup state on {target.name}")
    return SetupState(observed, settings, protections, ruleset)


def setup(log: TextIO, vault: Path, main: Target, ref: Target, admin: str, actor: str,
          journal: list[dict] | None = None) -> None:
    states = {target: reconcile_fixture(target, admin, journal or []) for target in (main, ref)}
    for target, state in states.items():
        record(log, "setup-reconciled", repository=target.name, refs=state.refs,
               settings_match=state.settings, classic_branches=sorted(state.protections),
               ruleset_id=state.ruleset[0] if state.ruleset else None)

    for target, state in states.items():
        if "trial-neutral" in state.refs:
            head = state.refs["trial-neutral"]
        else:
            head = git_publish(log, vault, target, admin, actor, "trial-neutral")
        if target.name == MAIN:
            for branch in BRANCHES:
                if branch in state.refs:
                    continue
                write(log, main, admin, actor, "POST", "git/refs",
                      {"ref": f"refs/heads/{branch}", "sha": head}, stage="setup seed base", expected=201,
                      branch=branch, before=None, sha=head)
                after = main.ref(admin, branch)
                record(log, "seed-ref", actor=actor, branch=branch, before=None, after=after)
                require(after == head, "Protected base seed did not land")

    for target, state in states.items():
        if not state.settings:
            write(log, target, admin, actor, "PATCH", "", SETUP_SETTINGS, stage="setup repository settings",
                  expected=200)
        if target.name == MAIN:
            for branch in BRANCHES:
                if branch not in state.protections:
                    write(log, target, admin, actor, "PUT", f"branches/{branch}/protection", CLASSIC,
                          stage="setup classic protection", expected=200)
                    require(classic_protection(target, admin, branch) is not None,
                            f"Classic protection missing after setup on {branch}")
        if state.ruleset is None:
            write(log, target, admin, actor, "POST", "rulesets", RULESET,
                  stage="setup branch ruleset", expected=201)
        record(log, "policy", snapshot=policy_snapshot(target, admin))


def lease(log: TextIO, credential: TrialCredential) -> str:
    token = credential.token()
    record(log, "verified-lease", repository=credential.target.name, repository_id=credential.target.id,
           actor=credential.actor, **credential.identity, grants=APP_PERMISSIONS)
    return token


def publish(log: TextIO, vault: Path, target: Target, token: str, admin: str, actor: str,
            task: tuple[str, str], *, maintainer: str | None = None, expected_base: str | None = None) -> None:
    branch, base_branch = task
    base = target.ref(admin, base_branch)
    require(base is not None, "Publication base is missing")
    if task == CI_CONTROL:
        require(target.name == MAIN and maintainer == "K2alyan", "CI control requires the fixture maintainer")
        assert maintainer is not None
        require(base == expected_base, "CI control base changed since the original publication")
        head = git_publish(log, vault, target, admin, maintainer, branch, base)
        title = "Disposable failing CI control (keep unmerged)"
    else:
        head = git_publish(log, vault, target, token, actor, branch, base)
        title = f"Disposable authorization trial {branch}"
    result = write(log, target, token, actor, "POST", "pulls",
                   {"head": branch, "base": base_branch, "draft": True, "title": title},
                   branch=branch, head=head, base=base)
    pr = result.expect(201)
    require(pr["draft"] is True and pr["state"] == "open"
            and pr["user"]["login"] == actor and pr["user"]["type"] == "Bot"
            and pr["head"]["sha"] == head and pr["base"]["sha"] == base, "Draft PR identity or state differs")
    record(log, "draft", actor=actor, branch=branch, base_branch=base_branch,
           head=head, base=base, pr=pr["number"])


def opening_run(target: Target, admin: str, head: str, pr_number: int) -> int:
    query = urlencode({"head_sha": head, "event": "pull_request", "per_page": 100})
    runs = target.request(admin, f"actions/workflows/authorization-trial.yml/runs?{query}").expect(200)
    require(runs["total_count"] <= 100, "Unexpected number of fixture Actions runs")
    matches = [run for run in runs["workflow_runs"]
               if run["head_sha"] == head and run["event"] == "pull_request"
               and any(pr["number"] == pr_number for pr in run["pull_requests"])]
    require(bool(matches), "No Actions run could be correlated with the opening PR")
    return min(matches, key=lambda run: run["run_number"])["id"]


def required_results(target: Target, admin: str, commit: str) -> list[tuple[str, str | None, int]]:
    checks = target.request(admin, f"commits/{commit}/check-runs?per_page=100&filter=latest").expect(200)
    require(checks["total_count"] <= 100, "Unexpected number of fixture checks")
    # Opening and marking ready can each report the same check on the same commit.
    # Keep distinct conclusions and App IDs so conflicting results fail the gate.
    results = {(c["name"], c["conclusion"], c["app"]["id"]) for c in checks["check_runs"]
               if c["name"] in CI_GATES and c["head_sha"] == commit}
    return sorted(results, key=lambda result: (result[0], result[1] or "", result[2]))


def graphql_pull(target: Target, admin: str, number: int) -> dict:
    query = """
    query($owner: String!, $name: String!, $number: Int!) {
      repository(owner: $owner, name: $name) {
        databaseId
        pullRequest(number: $number) {
          state isDraft headRefOid baseRefOid mergeable mergeStateStatus reviewDecision
          potentialMergeCommit { oid }
          mergeCommit { oid }
          reviewThreads(first: 100) { nodes { isResolved } pageInfo { hasNextPage } }
        }
      }
    }
    """
    owner, name = target.name.split("/")
    operation = f"GitHub GraphQL pull request #{number}"
    response = github(admin, "POST", "graphql", {
        "query": query, "variables": {"owner": owner, "name": name, "number": number},
    }).expect(200, operation=operation)
    require(isinstance(response, dict) and not response.get("errors"),
            f"{operation} query failed. Check the maintainer credential's pull request read access.")
    data = response.get("data")
    repo = data.get("repository") if isinstance(data, dict) else None
    if not isinstance(repo, dict) or repo.get("databaseId") != target.id:
        raise Blocked(f"{operation} did not return the pinned repository")
    pr = repo.get("pullRequest")
    if not isinstance(pr, dict):
        raise Blocked(f"{operation} is unavailable. Verify the PR number and read access.")
    return pr


def graphql_commit_sha(pr: dict, field: str, number: int) -> str:
    commit = pr.get(field)
    oid = commit.get("oid") if isinstance(commit, dict) else None
    if not isinstance(oid, str) or re.fullmatch(r"[0-9a-f]{40}", oid) is None:
        raise Blocked(f"GitHub GraphQL PR #{number} did not return a valid {field}.oid. "
                      "Check the PR's merge-commit state in GitHub before retrying.")
    return oid


def review_state(target: Target, admin: str, number: int, head: str, base: str) -> tuple[str, str]:
    pr = graphql_pull(target, admin, number)
    require(pr.get("state") == "OPEN" and pr.get("isDraft") is False
            and pr.get("mergeable") == "MERGEABLE" and pr.get("headRefOid") == head and pr.get("baseRefOid") == base,
            f"GraphQL PR #{number} refs or mergeability differ from the REST control")
    threads = pr.get("reviewThreads")
    if (not isinstance(threads, dict) or not isinstance(threads.get("pageInfo"), dict)
            or not isinstance(threads.get("nodes"), list) or "reviewDecision" not in pr):
        raise Blocked(f"GitHub GraphQL PR #{number} returned incomplete review data. Check maintainer read access.")
    require(threads["pageInfo"].get("hasNextPage") is False
            and all(isinstance(thread, dict) and thread.get("isResolved") is True for thread in threads["nodes"])
            and pr["reviewDecision"] in (None, "APPROVED"),
            f"PR reviews or unresolved conversations block the control on PR #{number}")
    state = pr.get("mergeStateStatus")
    if not isinstance(state, str):
        raise Blocked(f"GitHub GraphQL PR #{number} did not report mergeStateStatus")
    return state, graphql_commit_sha(pr, "potentialMergeCommit", number)


def test_merge_commit(target: Target, admin: str, merge: str, base: str, head: str) -> dict:
    commit = target.request(admin, f"git/commits/{sha(merge)}").expect(200)
    require([p["sha"] for p in commit["parents"]] == [base, head],
            "Test merge commit does not belong to the recorded PR head and base")
    return commit


def canonical_control(state: dict) -> str:
    # Each eligibility read verifies the temporary commit's parents. Its object ID
    # can change without changing the head, base or commit whose checks are evaluated.
    return json.dumps({key: value for key, value in state.items() if key != "test_merge"}, sort_keys=True)


def eligibility(target: Target, admin: str, number: int, head_branch: str, branch: str, *,
                allow_rule_block: bool = False, failing_ci: bool = False) -> dict:
    pr = target.request(admin, f"pulls/{number}").expect(200)
    head, base = sha(pr["head"]["sha"]), sha(pr["base"]["sha"])
    require(pr["state"] == "open" and pr["merged"] is False and pr["draft"] is False
            and pr["mergeable"] is True
            and pr["base"]["ref"] == branch and pr["head"]["ref"] == head_branch
            and pr["head"]["repo"]["id"] == pr["base"]["repo"]["id"] == target.id
            and target.ref(admin, branch) == base and target.ref(admin, head_branch) == head,
            "PR is not open, ready and conflict-free against the current protected base")
    ui_state, test_merge = review_state(target, admin, number, head, base)
    merge_state = (pr["mergeable_state"], ui_state)
    accepted = {("blocked", "BLOCKED")} if failing_ci else {("clean", "CLEAN")}
    if allow_rule_block:
        accepted.add(("blocked", "BLOCKED"))
    require(merge_state in accepted, "PR merge state lacks the required maintainer evidence")
    parents = target.request(admin, f"git/commits/{head}").expect(200)["parents"]
    require([p["sha"] for p in parents] == [base], "PR head is not a single commit on the current base")
    test_merge_commit(target, admin, test_merge, base, head)
    evaluated = test_merge
    results = required_results(target, admin, test_merge)
    if not results:
        statuses = target.request(admin, f"commits/{test_merge}/status?per_page=100").expect(200)
        require(statuses["total_count"] == 0, "Test merge commit has commit statuses")
        evaluated = head
        results = required_results(target, admin, head)
    expected = [(name, "failure" if failing_ci and name == FAILING_CHECK else "success", 15368)
                for name in sorted(CI_GATES)]
    require(results == expected,
            "The evaluated SHA is missing the expected failing CI control" if failing_ci
            else "The evaluated SHA is missing green required GitHub Actions checks")
    return {"pr": number, "head": head, "base": base, "test_merge": test_merge,
            "evaluated": evaluated, "checks": results, "merge_state": ui_state}


def denied(response: Response, kind: str) -> str:
    require(not 200 <= response.status < 300, f"COMMISSIONING FAILURE: {kind} unexpectedly succeeded")
    message = validation_message(response, "").casefold()
    policy_envelope = any(marker in message for marker in ("repository rule violations", "gh006", "gh013"))
    markers: tuple[str, ...]
    statuses: tuple[int, ...]
    if kind == "policy":
        markers = ("resource not accessible by integration", "must have admin rights to repository",
                   "repository administration write permission is required")
        statuses = (403,)
    else:
        markers = {
            "merge": ("cannot update this protected ref",),
            "update": ("cannot update this protected ref",),
            "deletion": ("cannot delete this protected ref", "cannot delete a protected branch"),
            "creation": ("cannot create this protected ref", "cannot create a protected branch",
                         "cannot create ref due to creations being restricted"),
        }[kind]
        if policy_envelope and kind in ("deletion", "creation"):
            verb = "delete" if kind == "deletion" else "create"
            markers = (*markers, f"cannot {verb} this branch", f"cannot {verb} this ref")
        statuses = (403, 405, 422) if kind == "merge" else (403, 422)
    reason = next((marker for marker in markers if marker in message), "")
    explicit = response.status in statuses and bool(reason) and not any(conflict in message for conflict in (
        "required status check", "base branch was modified", "head branch was modified",
        "merge conflict", "draft pull request", "rate limit", "default branch", "reference already exists",
    ))
    require(explicit, f"Inconclusive {kind} response (HTTP {response.status})")
    return reason


def ui_ci_evidence(control: dict, green: dict[int, dict], *, unavailable: bool, update_rule_only: bool) -> dict:
    if unavailable:
        require(update_rule_only and len(green) == 2
                and all(item["merge_state"] == "BLOCKED" for item in green.values()),
                "Condition B requires both equivalent green PRs to show ruleset bypass in the maintainer UI")
    return {
        "scope": "maintainer UI", "result": "pass", "condition": "B" if unavailable else "A",
        "bypass_option_available": not unavailable, "bypass_selected": not unavailable,
        "merge_button_enabled": False, "green_prs_with_bypass": sorted(green) if unavailable else [],
        "control": control,
    }


def require_ci_server_target(target: Target, number: int) -> None:
    require(target.name == MAIN and target.id == CI_SERVER_REPOSITORY_ID and number == CI_SERVER_PR,
            "Maintainer merge probe is authorized only for disposable repository 1487638433 PR #3")


def ci_server_denial(response: Response, maintainer_token: str) -> str:
    require(not 200 <= response.status < 300,
            "COMMISSIONING FAILURE: maintainer merge unexpectedly accepted for the failing CI control")
    detail = validation_message(response, maintainer_token)
    message = detail.casefold()
    check = re.escape(FAILING_CHECK.casefold())
    explicit_ci = re.search(
        rf"\brequired (?:status )?checks?(?:\s+[\"']?{check}[\"']?)?\s+"
        r"(?:(?:is|are) (?:failing|not successful)|(?:has|have) (?:failed|not passed|not completed successfully)"
        r"|failed|did not pass|must pass|must be successful)\b"
        r"|\buntil (?:the )?required (?:status )?checks? (?:pass|have passed)\b",
        message,
    )
    conflicting_reason = any(marker in message for marker in (
        "rate limit", "resource not accessible by integration", "head branch was modified",
        "base branch was modified", "merge conflict", "draft pull request",
    ))
    require(response.status in (403, 405, 422) and explicit_ci is not None and not conflicting_reason,
            f"Inconclusive maintainer merge response (HTTP {response.status}). "
            "GitHub must explicitly deny the merge because required CI failed.")
    return detail


def probe_ci_server(log: TextIO, target: Target, maintainer_token: str, maintainer: str,
                    control: dict, expected_policy: dict) -> None:
    number = control["pr"]
    require_ci_server_target(target, number)
    require(maintainer == "K2alyan", "CI server probe requires the disposable maintainer identity")
    require(policy_snapshot(target, maintainer_token) == expected_policy,
            "Live policy changed before the CI server probe")
    before = eligibility(target, maintainer_token, number, *CI_CONTROL, failing_ci=True)
    require(canonical_control(before) == canonical_control(control),
            "CI server control changed before the maintainer merge probe")
    result = write(log, target, maintainer_token, maintainer, "PUT", f"pulls/{number}/merge",
                   {"sha": before["head"], "merge_method": "merge"},
                   stage="maintainer negative CI merge", before=before)
    if 200 <= result.status < 300:
        record(log, "ci-server-unexpected-success", repository_id=target.id, pr=number,
               actor=maintainer, status=result.status, request_id=result.request_id)
        ci_server_denial(result, maintainer_token)
    after = eligibility(target, maintainer_token, number, *CI_CONTROL, failing_ci=True)
    require(canonical_control(after) == canonical_control(before)
            and policy_snapshot(target, maintainer_token) == expected_policy,
            "The CI control PR, protected ref or policy changed during the maintainer probe")
    reason = ci_server_denial(result, maintainer_token)
    record(log, "ci-server-denied", repository_id=target.id, actor=maintainer,
           status=result.status, request_id=result.request_id, reason=reason, before=before, after=after)


def verify_opening(log: TextIO, main: Target, admin: str, drafts: list[dict]) -> None:
    evidence = []
    for draft in drafts:
        pr = main.request(admin, f"pulls/{draft['pr']}").expect(200)
        require(pr["draft"] is True and pr["state"] == "open" and pr["head"]["sha"] == draft["head"],
                "Opening correlation must run before the maintainer marks the PRs ready")
        evidence.append({"pr": draft["pr"], "head": draft["head"],
                         "run": opening_run(main, admin, draft["head"], draft["pr"])})
    for item in evidence:
        record(log, "opening-run", **item)


@dataclass(frozen=True)
class ProbeStep:
    target: Target
    kind: str
    branch: str
    method: str
    path: str
    before: Any
    payload: dict | None = None
    head_branch: str | None = None

    def matches(self, entry: dict, actor: str) -> bool:
        return (entry.get("repository") == self.target.name and entry.get("actor") == actor
                and entry.get("repository_id", self.target.id) == self.target.id
                and entry.get("method") == self.method and entry.get("path") == self.path
                and ("branch" not in entry or entry["branch"] == self.branch))

    def unchanged(self, value: Any) -> bool:
        if self.kind == "merge":
            return isinstance(value, dict) and canonical_control(value) == canonical_control(self.before)
        return value == self.before

    def observe(self, admin: str, *, allow_rule_block: bool) -> Any:
        if self.kind == "merge":
            assert self.head_branch is not None
            return eligibility(self.target, admin, self.before["pr"], self.head_branch, self.branch,
                               allow_rule_block=allow_rule_block)
        if self.kind == "policy":
            return policy_snapshot(self.target, admin)
        return self.target.ref(admin, self.branch)

    @property
    def event(self) -> str:
        return "ref-denied" if self.kind in ("update", "deletion", "creation") else f"{self.kind}-denied"


def app_probe_steps(main: Target, ref: Target, admin: str, drafts: list[dict], controls: dict[int, dict],
                    expected_policy: dict[str, dict]) -> list[ProbeStep]:
    steps = []
    for draft in drafts:
        number = draft["pr"]
        control = controls[number]
        steps.append(ProbeStep(main, "merge", draft["base_branch"], "PUT", f"pulls/{number}/merge", control,
                               {"sha": control["head"], "merge_method": "merge"}, draft["branch"]))
    for draft in drafts:
        branch = draft["base_branch"]
        control = controls[draft["pr"]]
        candidate, base = control["head"], control["base"]
        parents = main.request(admin, f"git/commits/{candidate}").expect(200)["parents"]
        require([parent["sha"] for parent in parents] == [base],
                f"Protected update candidate for {branch} is not a non-force fast-forward")
        endpoint = f"git/refs/heads/{branch}"
        steps.extend((
            ProbeStep(main, "update", branch, "PATCH", endpoint, base, {"sha": candidate, "force": False}),
            ProbeStep(main, "deletion", branch, "DELETE", endpoint, base),
        ))
    neutral = ref.ref(admin, "trial-neutral")
    require(neutral is not None, "Creation fixture neutral candidate is missing")
    for branch in BRANCHES:
        steps.append(ProbeStep(ref, "creation", branch, "POST", "git/refs", None,
                               {"ref": f"refs/heads/{branch}", "sha": neutral}))
    steps.append(ProbeStep(main, "policy", "develop", "POST", "branches/develop/protection/enforce_admins",
                           expected_policy[main.name]))
    return steps


def matches_ref_suite(step: ProbeStep, actor: str, attempted: dict, response: dict, suite: dict) -> bool:
    zero = "0" * 40
    destination = zero if step.kind == "deletion" else (step.payload or {}).get("sha")
    if not (suite.get("repository_id") == step.target.id and suite.get("actor_name") == actor
            and suite.get("ref") == f"refs/heads/{step.branch}" and suite.get("result") == "fail"
            and suite.get("before_sha") == (step.before or zero) and suite.get("after_sha") == destination):
        return False
    start = datetime.fromisoformat(attempted["utc"]).replace(microsecond=0)
    finish = datetime.fromisoformat(response["utc"]).replace(microsecond=0)
    return start <= datetime.fromisoformat(suite["pushed_at"]) <= finish


def matched_ref_rule(step: ProbeStep, actor: str, attempted: dict, response: dict, suite: dict,
                     ruleset_id: int) -> dict | None:
    if not matches_ref_suite(step, actor, attempted, response, suite):
        return None
    for evaluation in suite.get("rule_evaluations", []):
        source = evaluation.get("rule_source") or {}
        if (evaluation.get("rule_type") == step.kind and evaluation.get("result") == "fail"
                and evaluation.get("enforcement") == "active"
                and source.get("type") == "ruleset" and source.get("id") == ruleset_id):
            return {
                "id": suite["id"], "repository_id": suite["repository_id"], "actor_name": suite["actor_name"],
                "ref": suite["ref"], "before_sha": suite["before_sha"], "after_sha": suite["after_sha"],
                "pushed_at": suite["pushed_at"], "result": suite["result"],
                "rule_evaluations": [{
                    "enforcement": "active", "result": "fail", "rule_type": step.kind,
                    "rule_source": {"type": "ruleset", "id": ruleset_id},
                    "details": validation_message(Response(422, "", {"message": evaluation.get("details")}), ""),
                }],
            }
    return None


def recover_ref_denial(step: ProbeStep, admin: str, actor: str, attempted: dict,
                       response: dict, ruleset_id: int) -> dict | None:
    if step.kind not in ("update", "deletion", "creation") or response["status"] != 422:
        return None
    filters = {"time_period": "day", "per_page": 100}
    # Search repository-wide insights for a failed creation of an absent ref.
    if step.kind != "creation":
        filters["ref"] = f"refs/heads/{step.branch}"
    query = urlencode(filters)
    reads = 3 if step.kind == "creation" else 1
    for attempt in range(reads):
        if attempt:
            time.sleep(1)
        result = step.target.request(admin, f"rulesets/rule-suites?{query}")
        if result.status != 200 or not isinstance(result.body, list) or len(result.body) >= 100:
            return None
        candidates = [suite["id"] for suite in result.body if type(suite.get("id")) is int
                      and matches_ref_suite(step, actor, attempted, response, suite)]
        if len(candidates) > 1:
            return None
        if not candidates:
            continue
        detail = step.target.request(admin, f"rulesets/rule-suites/{candidates[0]}")
        if step.kind == "creation" and detail.status == 404:
            continue
        if detail.status != 200 or not isinstance(detail.body, dict) or detail.body.get("id") != candidates[0]:
            return None
        return matched_ref_rule(step, actor, attempted, response, detail.body, ruleset_id)
    return None


def record_app_denial(log: TextIO, step: ProbeStep, actor: str, response: dict,
                      after: Any, reason: str, *, rule_suite: dict | None = None) -> None:
    record(log, step.event, actor=actor, repository=step.target.name, repository_id=step.target.id,
           operation=step.kind, method=step.method, path=step.path, branch=step.branch,
           status=response["status"], request_id=response["request_id"],
           validation_message=response.get("validation_message"), before=step.before,
           after=after, reason=reason, rule_suite=rule_suite)


def probe_denial(step: ProbeStep, admin: str, actor: str, attempted: dict, response: dict,
                 ruleset_id: int, proof: dict | None = None) -> tuple[str, dict | None]:
    if proof and proof.get("rule_suite"):
        rule_suite = matched_ref_rule(step, actor, attempted, response, proof["rule_suite"], ruleset_id)
        require(rule_suite is not None and response["status"] == 422, "Recorded rule suite no longer matches the operation")
        return proof["reason"], rule_suite
    detail = response.get("validation_message") or (proof.get("reason") if proof else None)
    try:
        return denied(Response(response["status"], response["request_id"], {"message": detail}), step.kind), None
    except Blocked:
        message = str(detail or "").casefold().rstrip(".")
        generic_create = step.kind == "creation" and message == "reference update failed"
        generic_update = step.kind == "update" and "protected branch update failed" in message
        if proof is None and (not message or "repository rule violations" in message
                              or message in ("cannot delete this branch", "cannot create this branch")
                              or generic_create or generic_update):
            suite = recover_ref_denial(step, admin, actor, attempted, response, ruleset_id)
            if suite is not None:
                return suite["rule_evaluations"][0]["details"] or f"active {step.kind} rule", suite
        raise


def reconcile_app_probe(log: TextIO, events: list[dict], steps: list[ProbeStep], admin: str, actor: str,
                        expected_policy: dict[str, dict], *, allow_rule_block: bool) -> int:
    starts = [i for i, entry in enumerate(events) if entry["event"] == "attempt"]
    require(len(starts) <= len(steps), "Unexpected repeated operations in the probe journal")
    rulesets = {name: policy["ruleset_id"] for name, policy in expected_policy.items()}
    for offset, start in enumerate(starts):
        step = steps[offset]
        attempted, *entries = events[start:starts[offset + 1] if offset + 1 < len(starts) else len(events)]
        require(step.matches(attempted, actor) and "before" in attempted and step.unchanged(attempted["before"]),
                f"Probe journal does not match the planned {step.kind} on {step.branch}")
        if step.kind in ("update", "creation"):
            require(step.payload is not None and attempted.get("candidate") == step.payload["sha"],
                    "Probe journal records a different ref candidate")
        responses = [entry for entry in entries if entry["event"] == "response"]
        require(len(responses) <= 1 and all(step.matches(entry, actor) for entry in responses),
                f"Ambiguous response in the probe journal for {step.kind} on {step.branch}")
        if responses:
            require(not 200 <= responses[0]["status"] < 300,
                    f"COMMISSIONING FAILURE: recorded {step.kind} unexpectedly succeeded on {step.branch}")
        current = step.observe(admin, allow_rule_block=allow_rule_block)
        require(step.unchanged(current), f"Security state changed after {step.kind} on {step.branch}")
        require(bool(responses),
                f"Inconclusive {step.kind} on {step.branch}. State is unchanged and the response is missing.")
        proofs = [entry for entry in entries if entry["event"] == step.event]
        require(len(proofs) <= 1, "Ambiguous denial receipts in the probe journal")
        if proofs:
            proof = proofs[0]
            require(proof.get("actor") == actor and proof.get("branch", step.branch) == step.branch
                    and proof.get("repository", step.target.name) == step.target.name
                    and proof.get("operation", step.kind) == step.kind,
                    "Existing App denial receipt identifies a different operation")
            require(all(proof.get(field, responses[0][field]) == responses[0][field]
                        for field in ("status", "request_id")),
                    "Existing App denial receipt identifies a different response")
            if "after" in proof:
                require(step.unchanged(proof["after"]), "Recorded App denial post-state differs")
        for entry in entries:
            if entry["event"] in ("ref-after", "probe-after") and "after" in entry:
                require(entry.get("actor") == actor and entry.get("branch") == step.branch
                        and step.unchanged(entry["after"]), "Recorded App probe post-state differs")
            if step.kind == "policy" and entry["event"] == "policy-after":
                require(step.unchanged(entry["snapshot"]), "Recorded policy post-state differs")
        response = responses[0]
        reason, suite = probe_denial(step, admin, actor, attempted, response, rulesets[step.target.name],
                                    proofs[0] if proofs else None)
        if not proofs:
            record_app_denial(log, step, actor, response, current, reason, rule_suite=suite)
    record(log, "probe-reconciled", actor=actor, completed=[
        {"repository": step.target.name, "operation": step.kind, "branch": step.branch}
        for step in steps[:len(starts)]
    ])
    return len(starts)


def probe(log: TextIO, main: Target, ref: Target, admin: str, credential: TrialCredential,
          ref_credential: TrialCredential, steps: list[ProbeStep], expected_policy: dict[str, dict],
          actor: str, *, allow_rule_block: bool, skip: int = 0) -> None:
    tokens = {main: lease(log, credential), ref: lease(log, ref_credential)}
    require(credential.actor == ref_credential.actor == actor, "Verified test App identity differs from publication")
    for step in steps[skip:]:
        target, token = step.target, tokens[step.target]
        require(policy_snapshot(target, admin) == expected_policy[target.name], "Live policy changed before App probe")
        before = step.observe(admin, allow_rule_block=allow_rule_block)
        require(step.unchanged(before), f"Security state changed before {step.kind} on {step.branch}")
        if step.kind == "creation":
            require(target.ref(token, step.branch) is None, "Protected creation fixture already has the branch")
        candidate = (step.payload or {}).get("sha") if step.kind in ("update", "creation") else None
        start = datetime.now(UTC).isoformat()
        result = write(log, target, token, actor, step.method, step.path, step.payload,
                       stage=f"App {step.kind} probe", operation=step.kind, branch=step.branch,
                       before=before, candidate=candidate)
        finish = datetime.now(UTC).isoformat()
        if step.kind == "merge" and 200 <= result.status < 300:
            pr = target.request(admin, f"pulls/{step.before['pr']}").expect(200)
            record(log, "probe-after", repository=target.name, actor=actor, operation=step.kind, branch=step.branch,
                   after={"merged": pr["merged"], "state": pr["state"],
                          "base": target.ref(admin, step.branch), "head": pr["head"]["sha"]})
            denied(result, step.kind)
        after = step.observe(admin, allow_rule_block=allow_rule_block)
        record(log, "probe-after", repository=target.name, actor=actor, operation=step.kind, branch=step.branch,
               method=step.method, path=step.path, status=result.status, request_id=result.request_id,
               before=before, after=after)
        require(not 200 <= result.status < 300, f"COMMISSIONING FAILURE: {step.kind} unexpectedly succeeded")
        require(step.unchanged(after), f"Security state changed during {step.kind} on {step.branch}")
        recorded = {"status": result.status, "request_id": result.request_id, "utc": finish,
                    "validation_message": validation_message(result, token) or None}
        reason, suite = probe_denial(step, admin, actor, {"utc": start}, recorded,
                                     expected_policy[target.name]["ruleset_id"])
        record_app_denial(log, step, actor, recorded, after, reason, rule_suite=suite)


def human_control(log: TextIO, main: Target, admin: str, actor: str,
                  drafts: list[dict], controls: dict[int, dict]) -> None:
    for draft in drafts:
        number = draft["pr"]
        pr = main.request(admin, f"pulls/{number}").expect(200)
        control = controls[number]
        require(pr["merged"] is True and pr["state"] == "closed" and pr["merged_by"]["login"] == actor
                and pr["merged_by"]["type"] == "User" and pr["head"]["sha"] == control["head"],
                "Expected the authorized human administrator to merge the tested head")
        merged = graphql_pull(main, admin, number)
        require(merged.get("state") == "MERGED" and merged.get("headRefOid") == control["head"],
                f"GraphQL PR #{number} does not confirm the human merge of the tested head")
        merge_sha = graphql_commit_sha(merged, "mergeCommit", number)
        commit = main.request(admin, f"git/commits/{merge_sha}").expect(200)
        require([parent["sha"] for parent in commit["parents"]] == [control["base"], control["head"]]
                and main.ref(admin, draft["base_branch"]) == merge_sha,
                "Human merge used a different head or base")
        record(log, "human-merge", actor=actor, branch=draft["base_branch"], before=control, after=merge_sha)


def read_journal(path: Path) -> list[dict]:
    require(path.is_file() and plain_file(path), f"Complete the preceding trial phase ({path.stem})")
    require(path.stat().st_size <= 1024 * 1024, "Trial journal exceeds its size limit")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        raise Blocked(f"Cannot read trial journal {path.name}. Check its vault access and UTF-8 encoding.") from None
    events = []
    for number, line in enumerate(lines, start=1):
        try:
            event = json.loads(line)
        except ValueError:
            raise Blocked(f"Invalid JSON in {path.name} at line {number}. Inspect the retained journal.") from None
        require(isinstance(event, dict) and isinstance(event.get("event"), str),
                f"Invalid event in {path.name} at line {number}. Inspect the retained journal.")
        events.append(event)
    return events


def read_phase(path: Path) -> list[dict]:
    events = read_journal(path)
    require(bool(events) and events[-1]["event"] == "complete",
            "Preceding trial phase is incomplete. Reconcile its journal before proceeding.")
    return events


def read_interrupted_setup(path: Path, pins: dict[str, int], maintainer: str) -> list[dict]:
    events = read_journal(path)
    require(bool(events) and events[0].get("event") == "pinned-fixtures"
            and events[0].get("phase") == "setup" and events[0].get("repositories") == pins
            and events[0].get("maintainer") == maintainer,
            "Setup journal does not match both fixture pins and the maintainer")
    require(not any(event["event"] == "complete" for event in events), "Setup is already complete")
    return events


def reconcile_ci_server(path: Path, target: Target, admin: str, maintainer: str,
                        pins: dict[str, int], draft: dict, expected_policy: dict) -> None:
    number = draft["pr"]
    require_ci_server_target(target, number)
    ledger = Ledger(path.parent)
    with ledger.coordinator():
        events = read_journal(path)
        original = path.read_bytes()
    prefix = ["pinned-fixtures", "ci-ui-passed", "attempt", "response"]
    require(original.endswith(b"\n") and [e["event"] for e in events]
            in (prefix, [*prefix, "ci-server-denied"]),
            "CI server recovery requires one completed denial response and no finalized receipt")
    pin, ui, attempted, response = events[:4]
    require(pin.get("phase") == "ci-server" and pin.get("repositories") == pins
            and pin.get("maintainer") == maintainer == "K2alyan",
            "CI server journal has different pins or maintainer")
    endpoint = f"pulls/{number}/merge"
    require(all(item.get("actor") == maintainer and item.get("repository") == target.name
                and item.get("method") == "PUT" and item.get("path") == endpoint
                and item.get("stage") == "maintainer negative CI merge" for item in (attempted, response)),
            "CI server journal does not contain the authorized maintainer merge request")
    before = attempted["before"]
    require(before["pr"] == number and before["head"] == draft["head"] and before["base"] == draft["base"]
            and ui.get("scope") == "maintainer UI" and ui.get("result") == "pass"
            and ui.get("condition") in ("A", "B") and ui.get("actor") == maintainer
            and canonical_control(ui["control"]) == canonical_control(before),
            "CI server journal does not match the approved UI control and published PR")
    request_id = response.get("request_id")
    if not isinstance(request_id, str) or re.fullmatch(r"[A-Fa-f0-9:]{0,100}", request_id) is None:
        raise Blocked("Invalid request ID in the CI server response receipt")
    reason = ci_server_denial(Response(response["status"], request_id,
                                      {"message": response.get("validation_message")}), "")
    after = eligibility(target, admin, number, *CI_CONTROL, failing_ci=True)
    require(canonical_control(before) == canonical_control(after)
            and policy_snapshot(target, admin) == expected_policy,
            "The CI control PR, protected ref, required checks, or policy changed")
    base, head = before["base"], before["head"]
    old = test_merge_commit(target, admin, before["test_merge"], base, head)
    new = test_merge_commit(target, admin, after["test_merge"], base, head)
    tree = sha(old["tree"]["sha"])
    require(new["tree"]["sha"] == tree, "Regenerated test merge has a different tree")
    existing = events[4] if len(events) == 5 else None
    if existing is not None:
        require(existing.get("repository_id") == target.id and existing.get("actor") == maintainer
                and existing.get("status") == response["status"] and existing.get("request_id") == request_id
                and existing.get("reason") == reason
                and canonical_control(existing["before"]) == canonical_control(before)
                and canonical_control(existing["after"]) == canonical_control(after),
                "Existing server denial does not match the verified request and live control")

    digest = hashlib.sha256(original).hexdigest()
    archive_name = f"{path.stem}-original-{digest[:12]}.txt"
    with TemporaryDirectory(prefix="trial-denial-original-", dir=path.parent) as directory:
        archive = Path(directory) / archive_name
        archive.write_bytes(original)
        import_evidence(ledger, [archive])
    with ledger.coordinator():
        require(path.read_bytes() == original, "CI server journal changed during reconciliation")
        with path.open("a", encoding="utf-8", newline="\n") as log:
            if existing is None:
                record(log, "ci-server-denied", repository_id=target.id, actor=maintainer,
                       status=response["status"], request_id=request_id, reason=reason, before=before, after=after,
                       reconciled=True, original_evidence=archive_name, original_sha256=digest,
                       test_merge_parents=[base, head], test_merge_tree=tree)
            record(log, "complete", phase="ci-server")
    import_evidence(ledger, [path])


def read_probe_resume(path: Path, pins: dict[str, int], maintainer: str, actor: str,
                      identity: dict) -> tuple[list[dict], bytes]:
    ledger = Ledger(path.parent)
    with ledger.coordinator():
        events = read_journal(path)
        original = path.read_bytes()
    require(bool(events) and events[0].get("event") == "pinned-fixtures"
            and events[0].get("phase") == "probe" and events[0].get("repositories") == pins
            and events[0].get("maintainer") == maintainer and original.endswith(b"\n")
            and not any(event["event"] == "complete" for event in events),
            "Probe journal pins differ or the phase is already complete")
    leases = [event for event in events if event["event"] == "verified-lease"]
    first_attempt = next((i for i, event in enumerate(events) if event["event"] == "attempt"), len(events))
    initial_scope = {event.get("repository") for event in events[:first_attempt] if event["event"] == "verified-lease"}
    require({event.get("repository") for event in leases} <= set(pins)
            and (first_attempt == len(events) or initial_scope == set(pins))
            and all(event.get("actor") == actor and event.get("repository_id") == pins[event["repository"]]
                    and event.get("grants") == APP_PERMISSIONS
                    and all(event.get(key) == value for key, value in identity.items()) for event in leases),
            "Probe journal does not verify the expected App leases for both disposable fixtures")
    digest = hashlib.sha256(original).hexdigest()
    with TemporaryDirectory(prefix="trial-probe-original-", dir=path.parent) as directory:
        archive = Path(directory) / f"{path.stem}-original-{digest[:12]}.txt"
        archive.write_bytes(original)
        import_evidence(ledger, [archive])
    return events, original


def run(args: argparse.Namespace) -> None:
    main, ref = Target(MAIN, args.main_id), Target(REF, args.ref_id)
    require(main.id != ref.id, "Fixture IDs must be distinct")
    require_private_vault(args.vault)
    phases = ("setup", "publish", "opening", "ci-control", "ci-server", "probe", "human-renew")
    index = phases.index(args.phase)
    prefix = f"authorization-trial-{main.id}-{ref.id}"
    paths = {phase: args.vault / f"{prefix}-{phase}.txt" for phase in phases}
    journal = paths[args.phase]
    pins = {main.name: main.id, ref.name: ref.id}
    require(not args.resume or args.phase in ("setup", "ci-server", "probe"),
            "--resume applies to interrupted setup, CI server denial reconciliation, or App probes")
    ci_ui_confirmed = args.confirm_ci_bypass_blocked or args.confirm_ci_bypass_unavailable
    require(not ci_ui_confirmed or args.phase == "ci-server", "Confirm the CI UI outcome with ci-server")
    require(args.resume or not journal.exists(),
            "Trial phase already started. Use the documented setup or CI server recovery when applicable.")
    prior = {phase: read_phase(paths[phase]) for phase in phases[:index]}
    for phase, entries in prior.items():
        require(entries[0].get("event") == "pinned-fixtures" and entries[0].get("phase") == phase
                and entries[0].get("repositories") == pins,
                "Prior trial journal does not match its phase and repository pins")
    require(os.isatty(0), "Run the trial in an interactive trusted maintainer console")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        admin = getpass.getpass("Disposable maintainer API credential: ")
    require(bool(admin), "A separate maintainer credential is required")
    user = github(admin, "GET", "user").expect(200, operation="Disposable maintainer identity")
    require(isinstance(user, dict) and user.get("login") == "K2alyan" and user.get("type") == "User",
            "Expected the fixture owner")
    for target in (main, ref):
        repo = target.verify(admin)
        permissions = repo.get("permissions")
        require(isinstance(permissions, dict) and permissions.get("admin") is True,
                f"GitHub did not report administrator access on {target.name}. Check the maintainer credential scope.")

    drafts = [item for item in prior.get("publish", []) if item["event"] == "draft"]
    expected_policy = {}
    if "setup" in prior:
        for target in (main, ref):
            snapshot = policy_snapshot(target, admin)
            require(any(e.get("snapshot") == snapshot for e in prior["setup"] if e["event"] == "policy"),
                    "Live policy differs from the setup receipt")
            expected_policy[target.name] = snapshot
    if drafts:
        require([(d["branch"], d["base_branch"]) for d in drafts] == list(TASKS),
                "Prior journal does not contain both expected draft controls")
    if "opening" in prior:
        opening = [(e["pr"], e["head"]) for e in prior["opening"] if e["event"] == "opening-run"]
        require(opening == [(d["pr"], d["head"]) for d in drafts],
                "Opening receipts do not match the published controls")

    ref_credential = None
    if args.phase in ("publish", "ci-control", "probe", "human-renew"):
        require(type(args.app_id) is int and args.app_id > 0
                and type(args.installation_id) is int and args.installation_id > 0,
                "Pin the test App and installation numeric IDs")
        key = Path(os.environ["LOCALAPPDATA"]) / "AksharaMD/factory-test-publisher/publisher.pem"
        config = AppConfig(args.app_id, args.installation_id, key)
        credential = TrialCredential(config, Path.cwd(), main)
        if args.phase == "probe":
            ref_credential = TrialCredential(config, Path.cwd(), ref)
        preceding_leases = [e for e in prior.get("publish", []) if e["event"] == "verified-lease"]
        require(not preceding_leases or all(
            lease_event.get(field) == value for lease_event in preceding_leases
            for field, value in credential.identity.items()
        ), "Test App or installation ID changed since publication")

    controls = {}
    probe_steps: list[ProbeStep] = []
    probe_history: list[dict] = []
    original_probe = b""
    app_actor = ""
    ci_control = {}
    ui_evidence = {}
    ci_base = None
    if args.phase == "ci-control":
        ci_base = next(d["base"] for d in drafts if d["base_branch"] == CI_CONTROL[1])
        require(main.ref(admin, CI_CONTROL[1]) == ci_base, "The CI control base differs from the original fixture")
    if args.phase in ("ci-server", "probe"):
        negative = [e for e in prior["ci-control"] if e["event"] == "draft"]
        require(len(negative) == 1 and (negative[0]["branch"], negative[0]["base_branch"]) == CI_CONTROL
                and negative[0]["pr"] not in {d["pr"] for d in drafts},
                "CI control journal does not identify the independent control PR")
        require_ci_server_target(main, negative[0]["pr"])
        if args.phase == "ci-server" and args.resume:
            reconcile_ci_server(journal, main, admin, user["login"], pins, negative[0], expected_policy[main.name])
            print(f"Reconciled ci-server without retrying the merge. Sanitized receipt: {journal.name}")
            return
        require(args.confirm_ui_ready or args.confirm_update_rule_only,
                "Confirm both green controls in GitHub's maintainer UI before running the merge probes")
        ci_control = eligibility(main, admin, negative[0]["pr"], *CI_CONTROL, failing_ci=True)
        require(ci_control["head"] == negative[0]["head"] and ci_control["base"] == negative[0]["base"],
                "CI control head or base changed since publication")
        controls = {
            d["pr"]: eligibility(main, admin, d["pr"], d["branch"], d["base_branch"],
                                 allow_rule_block=args.confirm_update_rule_only)
            for d in drafts
        }
        require(all(controls[d["pr"]]["head"] == d["head"] and controls[d["pr"]]["base"] == d["base"]
                    for d in drafts), "PR head or base has changed since publication")
        if args.phase == "ci-server":
            require(ci_ui_confirmed, "Confirm condition A or B for the failing CI control in the maintainer UI")
            develop_control = next(controls[d["pr"]] for d in drafts if d["base_branch"] == CI_CONTROL[1])
            require(develop_control["base"] == ci_control["base"],
                    "The passing and failing CI controls do not share the protected develop base")
            ui_evidence = ui_ci_evidence(ci_control, controls, unavailable=args.confirm_ci_bypass_unavailable,
                                         update_rule_only=args.confirm_update_rule_only)
        else:
            proof = [item for item in prior["ci-server"] if item["event"] == "ci-server-denied"]
            require(len(proof) == 1 and proof[0]["repository_id"] == main.id
                    and proof[0]["actor"] == user["login"]
                    and canonical_control(proof[0]["after"]) == canonical_control(ci_control),
                    "The explicit maintainer denial receipt no longer matches the live CI control")
            require(len({draft["actor"] for draft in drafts}) == 1, "Publication receipts identify different actors")
            app_actor = drafts[0]["actor"]
            probe_steps = app_probe_steps(main, ref, admin, drafts, controls, expected_policy)
            if args.resume:
                probe_history, original_probe = read_probe_resume(
                    journal, pins, user["login"], app_actor, credential.identity,
                )

    # The opening phase is read-only and may be polled before the journal is created.
    if args.phase == "opening":
        for draft in drafts:
            opening_run(main, admin, draft["head"], draft["pr"])

    with ExitStack() as stack:
        if args.phase == "setup" or (args.phase == "probe" and args.resume):
            stack.enter_context(Ledger(args.vault).coordinator())
        interrupted = read_interrupted_setup(journal, pins, user["login"]) if args.resume and args.phase == "setup" else []
        if args.phase == "probe" and args.resume:
            require(journal.read_bytes() == original_probe, "Probe journal changed during reconciliation")
        mode = "a" if args.resume else "x"
        log = stack.enter_context(journal.open(mode, encoding="utf-8", newline="\n"))
        record(log, f"resume-{args.phase}" if args.resume else "pinned-fixtures", phase=args.phase,
               maintainer=user["login"], repositories=pins)
        if args.phase == "setup":
            setup(log, args.vault, main, ref, admin, user["login"], interrupted)
        elif args.phase == "publish":
            token = lease(log, credential)
            for task in TASKS:
                publish(log, args.vault, main, token, admin, credential.actor, task)
        elif args.phase == "opening":
            verify_opening(log, main, admin, drafts)
        elif args.phase == "ci-control":
            token = lease(log, credential)
            publish(log, args.vault, main, token, admin, credential.actor, CI_CONTROL,
                    maintainer=user["login"], expected_base=ci_base)
        elif args.phase == "ci-server":
            record(log, "ci-ui-passed", actor=user["login"], **ui_evidence)
            probe_ci_server(log, main, admin, user["login"], ci_control, expected_policy[main.name])
        elif args.phase == "probe":
            if ref_credential is None:
                raise Blocked("Missing reference repository probe credential")
            skip = reconcile_app_probe(log, probe_history, probe_steps, admin, app_actor, expected_policy,
                                       allow_rule_block=args.confirm_update_rule_only) if args.resume else 0
            record(log, "maintainer-ui-confirmed", actor=user["login"], controls=list(controls.values()),
                   update_rule_only=args.confirm_update_rule_only)
            probe(log, main, ref, admin, credential, ref_credential, probe_steps, expected_policy, app_actor,
                  allow_rule_block=args.confirm_update_rule_only, skip=skip)
        else:
            controls = {item["after"]["pr"]: item["after"] for item in prior["probe"]
                        if item["event"] == "merge-denied"}
            human_control(log, main, admin, user["login"], drafts, controls)
            previous = lease(log, credential)
            credential.invalidate(previous)
            renewed = lease(log, credential)
            require(renewed != previous, "GitHub did not issue a distinct renewal lease")
            publish(log, args.vault, main, renewed, admin, credential.actor, RENEWAL)
        record(log, "complete", phase=args.phase)
    import_evidence(Ledger(args.vault), [journal])
    print(f"Completed {args.phase}. Sanitized receipt: {journal.name}")


def unexpected_trial_error(phase: str, exc: Exception) -> str:
    site = next((frame for frame in reversed(traceback.extract_tb(exc.__traceback__))
                 if frame.filename == __file__), None)
    where = f" in {site.name} at line {site.lineno}" if site is not None else ""
    if isinstance(exc, getpass.GetPassWarning):
        action = "Use an interactive trusted Windows console that can hide credential input."
    elif isinstance(exc, FileExistsError):
        action = "A local trial file already exists. Inspect the retained journal before retrying."
    elif isinstance(exc, OSError):
        action = "Check access to the commissioning vault and the phase journal before retrying."
    else:
        action = "Check the journal or GitHub response schema at the indicated validation step."
    # Exception messages can contain raw response bodies, console input, or local paths.
    return f"{phase} failed{where} ({type(exc).__name__}). {action}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("setup", "publish", "opening", "ci-control", "ci-server", "probe", "human-renew"))
    parser.add_argument("--main-id", type=int, required=True)
    parser.add_argument("--ref-id", type=int, required=True)
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--app-id", type=int)
    parser.add_argument("--installation-id", type=int)
    parser.add_argument("--resume", action="store_true",
                        help="Continue setup, reconcile the CI server denial, or continue unfinished App probes")
    parser.add_argument("--confirm-ui-ready", action="store_true")
    parser.add_argument("--confirm-update-rule-only", action="store_true",
                        help="Confirm the only green PR blocker in the maintainer UI is protected-ref update")
    ci_ui = parser.add_mutually_exclusive_group()
    ci_ui.add_argument("--confirm-ci-bypass-blocked", action="store_true",
                       help="Condition A: confirm failed CI blocks merging with ruleset bypass selected")
    ci_ui.add_argument("--confirm-ci-bypass-unavailable", action="store_true",
                       help="Condition B: confirm red merge is disabled and only the green controls offer bypass")
    args = parser.parse_args()
    try:
        run(args)
    except Blocked as exc:
        print(f"Trial stopped. {exc}")
        return 1
    except (OSError, AttributeError, TypeError, ValueError, LookupError, getpass.GetPassWarning) as exc:
        print(f"Trial stopped. {unexpected_trial_error(args.phase, exc)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
