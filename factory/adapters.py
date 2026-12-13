"""Fixed Git and GitHub operations. Model output never becomes a command."""

import base64
import hashlib
import json
import os
import re
import shutil
import stat
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from .app_credential import INSTALLATION_TOKEN_RE, AppCredential
from .policy import (
    BASE,
    MAX_PATCH,
    NON_TEXT_CONTROLS,
    REPOSITORY,
    SECRET,
    Blocked,
    GovernanceMode,
    Ticket,
    require,
    review_diff_bytes,
)
from .process import invoke, sha

REMOTE = f"https://github.com/{REPOSITORY}.git"
CI_GATES = {"Fast Gate (Python 3.11)", "Fast Gate (Python 3.12)", "Integration (Python 3.11)"}
CI_CONCLUSIONS = {
    "action_required",
    "cancelled",
    "failure",
    "neutral",
    "skipped",
    "stale",
    "startup_failure",
    "success",
    "timed_out",
}
CI_ORDER = {"passed": 0, "pending": 1, "cancelled": 2, "failed": 3}
PRIVATE_TREE_NAMES = {
    ".git",
    ".codex",
    ".claude",
    ".agents",
    ".aws",
    ".mcp.json",
    ".ssh",
    ".gnupg",
    ".netrc",
    ".git-credentials",
    "credentials.json",
    "auth.json",
}
PRIVATE_TREE_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".ppk"}


def task_ref(branch: str) -> str:
    require(bool(re.fullmatch(r"factory/issue-[1-9][0-9]*", branch)), "Protected or invalid branch")
    return f"refs/heads/{branch}"


def check_outcome(name: str, conclusion: str | None) -> str:
    if conclusion is None:
        return "pending"
    if conclusion == "cancelled":
        return "cancelled"
    passing = {"success"} if name in CI_GATES else {"success", "neutral", "skipped"}
    return "passed" if conclusion in passing else "failed"


def git_push_env(token: str) -> dict[str, str]:
    """Build the authentication header for the fixed HTTPS remote."""
    require(bool(INSTALLATION_TOKEN_RE.fullmatch(token)), "Git push requires a verified installation token")
    basic = base64.b64encode(f"x-access-token:{token}".encode("ascii")).decode("ascii")
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{REMOTE}.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}


class GitHub:
    def __init__(self, cwd: Path, credential: AppCredential | None = None):
        self.cwd = cwd
        exe = shutil.which("gh.exe") or shutil.which("gh")
        if exe is None:
            raise Blocked("GitHub CLI is missing")
        self.exe = exe
        self._credential = credential

    def _request(self, path: str, *, paginate: bool = False, body: dict | None = None):
        if body is not None:
            branch = body.get("head")
            if not isinstance(branch, str):
                raise Blocked("A draft PR requires a task branch")
            require(
                path == "pulls" and not paginate and body.get("draft") is True and body.get("base") == BASE,
                "Only task draft PRs targeting develop may be created",
            )
            task_ref(branch)
            require(self._credential is not None, "Draft publication requires GitHub App authentication")
        endpoint = f"repos/{REPOSITORY}" + (f"/{path}" if path else "")
        args = [self.exe, "api", "--hostname", "github.com", endpoint]
        if paginate:
            args += ["--paginate", "--slurp"]
        if body is not None:
            args += ["--method", "POST", "--input", "-"]
        credential = self._credential
        for attempt in range(2):
            token = None
            if credential is not None:
                token = credential.token()
                require(
                    isinstance(token, str) and bool(INSTALLATION_TOKEN_RE.fullmatch(token)),
                    "Configured GitHub App did not provide an installation token",
                )
            result = invoke(
                args, self.cwd, data=json.dumps(body).encode() if body is not None else b"",
                stage="GitHub draft PR creation" if body is not None else "GitHub read",
                extra_env={"GH_TOKEN": token} if token is not None else None, check=False,
            )
            expired = token is not None and bool(re.search(rb"\bHTTP 401\b", result.stderr))
            if expired and credential is not None and token is not None:
                credential.invalidate(token)
            if not (expired and attempt == 0 and body is None):
                break
        require(result.returncode == 0, "GitHub request failed")
        try:
            document = json.loads(result.stdout)
        except (UnicodeError, ValueError) as exc:
            raise Blocked("Invalid GitHub response") from exc
        require(isinstance(document, list if paginate else dict), "Unexpected GitHub response structure")
        return document

    @staticmethod
    def _number(number: int) -> int:
        require(type(number) is int and number > 0, "Invalid GitHub issue or PR number")
        return number

    def issue_inventory(self) -> dict[int, dict]:
        """Fixed repository, open and closed issues. Never pass a private search query."""
        pages = self._request("issues?state=all&per_page=100", paginate=True)
        require(bool(pages) and all(isinstance(p, list) for p in pages), "Invalid GitHub inventory")
        issues = {}
        for page in pages:
            for item in page:
                require(isinstance(item, dict), "Invalid GitHub item")
                if "pull_request" in item:
                    continue
                n = self._number(item.get("number"))
                require(
                    n not in issues and isinstance(item.get("title"), str)
                    and "body" in item and (item["body"] is None or isinstance(item["body"], str))
                    and item.get("state") in ("open", "closed") and "updated_at" in item,
                    "Invalid or unstable GitHub issue inventory",
                )
                issues[n] = item
        require(bool(issues), "Empty GitHub issue inventory")
        return issues

    def issue(self, number: int) -> dict:
        issue = self._request(f"issues/{self._number(number)}")
        require(
            type(issue.get("number")) is int
            and issue["number"] == number
            and "pull_request" not in issue
            and issue.get("state") in ("open", "closed")
            and isinstance(issue.get("title"), str)
            and "body" in issue
            and (issue.get("body") is None or isinstance(issue["body"], str))
            and isinstance(issue.get("assignees"), list)
            and isinstance(issue.get("labels"), list)
            and all(
                isinstance(label, dict) and isinstance(label.get("name"), str) for label in issue["labels"]
            )
            and type(issue.get("comments")) is int
            and issue["comments"] >= 0,
            "Unexpected GitHub issue response",
        )
        return issue

    def issue_with_comments(self, number: int) -> tuple[dict, list[dict]]:
        issue = self.issue(number)
        pages = self._request(f"issues/{number}/comments?per_page=100", paginate=True)
        require(all(isinstance(page, list) for page in pages), "Unexpected GitHub comment page")
        comments = [comment for page in pages for comment in page]
        require(
            all(
                isinstance(comment, dict)
                and type(comment.get("id")) is int
                and "body" in comment
                and (comment["body"] is None or isinstance(comment["body"], str))
                for comment in comments
            ),
            "Unexpected GitHub comment response",
        )
        require(
            len(comments) == issue["comments"] == len({comment["id"] for comment in comments}),
            "GitHub issue comments changed or pagination was incomplete",
        )
        latest = self.issue(number)
        fields = ("title", "body", "state", "assignees", "labels", "comments", "updated_at")
        require(
            all(latest.get(field) == issue.get(field) for field in fields),
            "GitHub issue changed while its comments were being retrieved",
        )
        return latest, comments

    def candidate(self, ticket: Ticket) -> tuple[dict, list[dict], set[int]]:
        issue, comments = self.issue_with_comments(ticket.number)
        dependencies = set()
        for number in ticket.dependencies:
            dependency = self.issue(number)
            if dependency["state"] == "closed" and dependency.get("state_reason") == "completed":
                dependencies.add(number)
        return issue, comments, dependencies

    def require_protected_branches(self, mode: GovernanceMode) -> None:
        for branch in ("main", BASE):
            result = self._request(f"branches/{branch}")
            require(
                result.get("name") == branch and result.get("protected") is True,
                f"GitHub branch protection could not be verified for {branch}",
            )
            protection = self._request(f"branches/{branch}/protection")
            require(isinstance(protection, dict), f"Invalid branch protection for {branch}")
            reviews = protection.get("required_pull_request_reviews") or {}
            checks = protection.get("required_status_checks") or {}
            bypass = reviews.get("bypass_pull_request_allowances") or {}
            context_names = {
                check["context"] for check in checks.get("checks", [])
                if isinstance(check, dict) and check.get("app_id") == 15368
            }
            approvals = reviews.get("required_approving_review_count")
            if mode is GovernanceMode.team:
                # Team mode: at least one independent human reviewer, stale reviews dismissed.
                approval_ok = (
                    type(approvals) is int
                    and approvals >= 1
                    and reviews.get("dismiss_stale_reviews") is True
                )
            else:
                # Solo-maintainer mode: zero GitHub approvals permitted; human-controlled
                # merging and independent AI review enforce the review gate instead.
                approval_ok = type(approvals) is int and approvals >= 0
            require(
                approval_ok
                and not any(bypass.values())
                and checks.get("strict") is True
                and CI_GATES <= context_names
                and (protection.get("enforce_admins") or {}).get("enabled") is True
                and (protection.get("allow_force_pushes") or {}).get("enabled") is False
                and (protection.get("allow_deletions") or {}).get("enabled") is False,
                f"Required review, GitHub Actions checks, or bypass protections are missing on {branch}",
            )

    def require_publisher_policy(self) -> None:
        """Verify the App publisher and the repository's human-only merge policy."""
        credential = self._credential
        require(credential is not None, "Factory publishing requires a verified GitHub App installation")
        assert credential is not None
        # _request uses the verified, repository-scoped installation token.
        # Its Contents:write grant establishes write authority. GitHub can
        # report push=false or omit repository role fields for an installation.
        repository = self._request("")
        failures = []
        permissions = repository.get("permissions", {})
        if isinstance(permissions, dict):
            for role in ("admin", "maintain", "push"):
                if role in permissions and type(permissions[role]) is not bool:
                    failures.append(f"permissions.{role} is malformed (expected a boolean)")
                elif role != "push" and permissions.get(role) is True:
                    failures.append(f"permissions.{role} is true (unexpected elevated repository role)")
        else:
            failures.append("permissions is malformed (expected an object)")

        if "allow_auto_merge" not in repository:
            failures.append("allow_auto_merge is missing (must be explicitly false)")
        elif repository["allow_auto_merge"] is True:
            failures.append("allow_auto_merge is true (must be disabled)")
        elif repository["allow_auto_merge"] is not False:
            failures.append("allow_auto_merge is malformed (expected a boolean)")

        require(not failures, "Factory publisher policy failed. " + ". ".join(failures))
        self._require_human_ruleset(credential.ruleset_receipt())

    def _require_human_ruleset(self, receipt: dict) -> None:
        identifier = self._number(int(receipt.get("id", 0)))
        live = self._request(f"rulesets/{identifier}")
        types = {"creation", "update", "deletion"}
        refs = {"refs/heads/main", f"refs/heads/{BASE}"}
        require(
            live.get("id") == identifier and live.get("source_type") == "Repository"
            and str(live.get("source")).casefold() == REPOSITORY.casefold()
            and live.get("target") == "branch" and live.get("enforcement") == "active"
            and isinstance(live.get("updated_at"), str) and bool(live["updated_at"])
            and all(live.get(field) == receipt.get(field) for field in
                    ("source_type", "source", "target", "enforcement", "updated_at", "conditions", "rules")),
            "Maintainer ruleset receipt does not match the live active repository ruleset",
        )
        conditions = live.get("conditions")
        require(isinstance(conditions, dict) and conditions.keys() == {"ref_name"},
                "Protected branch ruleset has unexpected conditions")
        conditions = conditions["ref_name"]
        rules = live.get("rules")
        bypass = [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "pull_request"}]
        require(
            isinstance(conditions, dict) and conditions.keys() == {"include", "exclude"}
            and isinstance(conditions.get("include"), list) and len(conditions["include"]) == len(refs)
            and all(isinstance(ref, str) for ref in conditions["include"])
            and set(conditions["include"]) == refs
            and conditions.get("exclude") == []
            and isinstance(rules, list) and len(rules) == len(types)
            and all(isinstance(rule, dict) and not rule.get("parameters") for rule in rules)
            and {rule.get("type") for rule in rules} == types
            and receipt.get("bypass_actors") == bypass
            and ("bypass_actors" not in live or live["bypass_actors"] == bypass),
            "Protected refs require creation, update and deletion restrictions with only administrator PR bypass",
        )
        for branch in ("main", BASE):
            effective = self._request(f"rules/branches/{branch}", paginate=True)
            require(
                all(isinstance(page, list) and all(isinstance(rule, dict) for rule in page) for page in effective)
                and types <= {rule.get("type") for page in effective for rule in page
                              if rule.get("ruleset_id") == identifier},
                f"Human-only ruleset is not effective on {branch}",
            )

    def existing(self, branch: str) -> dict | None:
        task_ref(branch)
        owner, _ = REPOSITORY.split("/")
        query = urlencode({"state": "all", "head": f"{owner}:{branch}", "per_page": 100})
        pages = self._request(f"pulls?{query}", paginate=True)
        require(all(isinstance(page, list) for page in pages), "Unexpected GitHub PR page")
        matches = []
        for pr in (item for page in pages for item in page):
            require(isinstance(pr, dict), "Unexpected GitHub PR response")
            try:
                source = pr["head"]
                if (
                    source["ref"] == branch
                    and source["repo"]["full_name"].casefold() == REPOSITORY.casefold()
                ):
                    matches.append(pr)
            except (AttributeError, KeyError, TypeError) as exc:
                raise Blocked("Unexpected GitHub PR source") from exc
        require(len(matches) <= 1, "More than one PR already exists for the task branch")
        return matches[0] if matches else None

    def pull_request(self, number: int) -> dict:
        pr = self._request(f"pulls/{self._number(number)}")
        require(
            type(pr.get("number")) is int
            and pr["number"] == number
            and pr.get("state") in ("open", "closed"),
            "Unexpected GitHub PR response",
        )
        return pr

    def open_work_conflict(self, ticket: Ticket) -> str | None:
        """Find a competing open PR without using PR text as agent input."""
        paths = {name.casefold() for name in ticket.paths}
        reference = re.compile(
            rf"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?|refs?|references?)\s+"
            rf"(?:https://github\.com/{re.escape(REPOSITORY)}/issues/|(?:{re.escape(REPOSITORY)})?#)"
            rf"{self._number(ticket.number)}\b",
            re.IGNORECASE,
        )
        pages = self._request("pulls?state=open&per_page=100", paginate=True)
        require(all(isinstance(page, list) for page in pages), "Unexpected GitHub open PR page")
        for pr in (item for page in pages for item in page):
            require(
                isinstance(pr, dict)
                and type(pr.get("number")) is int
                and pr["number"] > 0
                and pr.get("state") == "open"
                and isinstance(pr.get("title"), str)
                and "body" in pr
                and (pr["body"] is None or isinstance(pr["body"], str))
                and isinstance(pr.get("head"), dict)
                and isinstance(pr["head"].get("sha"), str),
                "Unexpected GitHub open PR response",
            )
            number = pr["number"]
            if reference.search(f"{pr['title']}\n{pr['body'] or ''}"):
                return f"Open PR #{number} already references this issue"
            head = sha(pr["head"]["sha"])
            files = self._request(f"pulls/{number}/files?per_page=100", paginate=True)
            require(all(isinstance(page, list) for page in files), "Unexpected GitHub PR file page")
            names = set()
            changed = set()
            for file in (entry for page in files for entry in page):
                require(
                    isinstance(file, dict)
                    and isinstance(file.get("filename"), str)
                    and bool(file["filename"])
                    and ("previous_filename" not in file or isinstance(file["previous_filename"], str)),
                    "Unexpected GitHub PR file response",
                )
                names.add(file["filename"])
                changed.add(file["filename"].casefold())
                if file.get("previous_filename"):
                    changed.add(file["previous_filename"].casefold())
            current = self.pull_request(number)
            if current["state"] == "closed":
                continue
            require(
                isinstance(current.get("head"), dict)
                and current["head"].get("sha") == head
                and type(current.get("changed_files")) is int
                and current["changed_files"] == len(names) == sum(len(page) for page in files),
                f"GitHub file scope could not be verified for open PR #{number}",
            )
            if paths.intersection(changed):
                return f"Open PR #{number} overlaps the approved file scope"
        return None

    def draft(self, ticket: Ticket, head: str, body: str) -> dict:
        sha(head)
        require(self.existing(ticket.branch) is None, "A PR already exists for the task branch")
        require(
            bool(body.strip()) and len(body) <= 60_000 and not SECRET.search(body), "Unsafe draft PR body"
        )
        response = self._request(
            "pulls",
            body={
                "head": ticket.branch,
                "base": BASE,
                "draft": True,
                "title": f"Address AksharaMD issue #{ticket.number}",
                "body": body,
            },
        )
        self.validate_pr(response, ticket.branch, head)
        require(
            response.get("draft") is True and response.get("state") == "open",
            "GitHub did not return an open draft PR",
        )
        return response

    @staticmethod
    def validate_pr(pr: dict, branch: str, head: str) -> None:
        task_ref(branch)
        sha(head)
        reason = "GitHub PR does not match the approved task commit"
        try:
            number = pr["number"]
            source = pr["head"]
            base = pr["base"]
            require(
                type(number) is int
                and number > 0
                and base["ref"] == BASE
                and base["repo"]["full_name"].casefold() == REPOSITORY.casefold()
                and source["ref"] == branch
                and source["sha"] == head
                and source["repo"]["full_name"].casefold() == REPOSITORY.casefold()
                and pr["html_url"] == f"https://github.com/{REPOSITORY}/pull/{number}",
                reason,
            )
        except (AttributeError, KeyError, TypeError) as exc:
            raise Blocked(reason) from exc

    def checks(self, head: str) -> tuple[str, dict]:
        pages = self._request(f"commits/{sha(head)}/check-runs?filter=latest&per_page=100", paginate=True)
        require(
            all(isinstance(page, dict) and isinstance(page.get("check_runs"), list) for page in pages),
            "Unexpected GitHub check page",
        )
        checks: dict[str, str | None] = {}
        for check in (item for page in pages for item in page["check_runs"]):
            require(
                isinstance(check, dict)
                and isinstance(check.get("name"), str)
                and check.get("head_sha") == head
                and check.get("status")
                in ("queued", "in_progress", "completed", "requested", "waiting", "pending"),
                "Unexpected GitHub check response",
            )
            name = check["name"]
            if name in CI_GATES:
                app = check.get("app")
                require(
                    isinstance(app, dict) and app.get("slug") == "github-actions",
                    "Required check was not reported by GitHub Actions",
                )
            value = check.get("conclusion") if check["status"] == "completed" else None
            require(
                (value is None and check["status"] != "completed")
                or (isinstance(value, str) and value in CI_CONCLUSIONS),
                "Unexpected GitHub check conclusion",
            )
            if (
                name not in checks
                or CI_ORDER[check_outcome(name, value)] > CI_ORDER[check_outcome(name, checks[name])]
            ):
                checks[name] = value
        outcomes = [check_outcome(name, value) for name, value in checks.items()]
        if not CI_GATES <= checks.keys():
            outcomes.append("pending")
        return max(outcomes, key=CI_ORDER.__getitem__), checks


class Repository:
    def __init__(self, root: Path, hooks: Path, worktrees: Path, credential: AppCredential | None = None):
        self.root = root
        self.hooks = hooks
        self.worktrees = worktrees
        self.credential = credential
        exe = shutil.which("git.exe") or shutil.which("git")
        if exe is None:
            raise Blocked("Git is missing")
        self.exe = exe
        self.lock = threading.Lock()

    def git(
        self,
        cwd: Path,
        *args: str,
        stage: str = "Git operation",
    ) -> bytes:
        return invoke(
            [
                self.exe,
                "-c",
                f"core.hooksPath={self.hooks.as_posix()}",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "push.followTags=false",
                "--literal-pathspecs",
                *args,
            ],
            cwd,
            stage=stage,
        ).stdout

    def _remote_git(self, *args: str, credential: AppCredential | None = None, stage: str = "Git remote read") -> bytes:
        require(args[0] in {"ls-remote", "fetch", "push"} and REMOTE in args,
                "Unexpected Git transport command or remote")
        credential = credential or self.credential
        require(args[0] != "push" or credential is not None, "Git push requires GitHub App authentication")
        objects = self.git(self.root, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        object_dir = Path(objects.decode("utf-8").strip()).resolve(strict=True)
        env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OBJECT_DIRECTORY": str(object_dir)}
        with TemporaryDirectory(prefix="factory-git-transport-", dir=self.hooks.parent) as directory:
            cwd = Path(directory)
            command = [
                self.exe, "-c", f"core.hooksPath={self.hooks.as_posix()}",
                "-c", "credential.helper=", "-c", "http.followRedirects=false", "-c", "http.sslVerify=true",
                "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
            ]
            invoke([*command, "init", "--bare", "--template=", "--quiet"], cwd,
                   extra_env={k: v for k, v in env.items() if k != "GIT_OBJECT_DIRECTORY"}, stage="Git transport setup")
            if credential is not None:
                env.update(git_push_env(credential.token()))
            return invoke([*command, *args], cwd, extra_env=env, stage=stage).stdout

    def check_checkout(self, path: Path, ref: str, base: str) -> None:
        require(
            self.git(path, "symbolic-ref", "--quiet", "HEAD").decode().strip() == ref,
            "Task worktree is on an unexpected branch",
        )
        require(
            self.git(path, "rev-parse", "--verify", "HEAD").decode().strip() == sha(base),
            "Task worktree head changed",
        )

    @staticmethod
    def _check_worktree_root(path: Path) -> None:
        attrs = path.lstat()
        require(
            stat.S_ISDIR(attrs.st_mode)
            and not (getattr(attrs, "st_file_attributes", 0) & 0x400)
            and path.resolve(strict=True) == path,
            "Task worktree root changed",
        )

    def _check_linked_worktree(self, path: Path) -> None:
        self._check_worktree_root(path)
        locations = (
            self.git(
                path,
                "rev-parse",
                "--path-format=absolute",
                "--show-toplevel",
                "--git-dir",
                "--git-common-dir",
            )
            .decode("utf-8")
            .splitlines()
        )
        require(
            len(locations) == 3 and all(Path(name).is_absolute() for name in locations),
            "Unexpected Git task worktree locations",
        )
        checkout, metadata, shared = (Path(name).resolve(strict=True) for name in locations)
        controller_shared = Path(
            self.git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir")
            .decode("utf-8")
            .strip()
        ).resolve(strict=True)
        require(
            checkout == path and shared == controller_shared and metadata.parent == shared / "worktrees",
            "Task checkout is not a linked worktree of the controller repository",
        )

    def prepare(self, ticket: Ticket, path: Path) -> tuple[str, dict[str, bytes]]:
        ref = task_ref(ticket.branch)
        with self.lock:
            require(
                self.worktrees.is_absolute()
                and self.worktrees.resolve(strict=True) == self.worktrees
                and path == self.worktrees / str(ticket.number)
                and not path.is_relative_to(self.root)
                and not self.root.is_relative_to(path),
                "Task worktree is outside its designated directory",
            )
            require(not os.path.lexists(path), "Task worktree path already exists")
            require(
                not self.git(self.root, "for-each-ref", "--format=%(refname)", ref),
                "Task branch already exists locally",
            )
            self._check_remote_destination()
            require(
                not self._remote_git("ls-remote", "--heads", REMOTE, ref),
                "Task branch already exists remotely",
            )
            integration_ref = f"refs/heads/{BASE}"
            tip = self._remote_git("ls-remote", "--exit-code", "--heads", REMOTE, integration_ref)
            fields = tip.decode("ascii").strip().split("\t")
            require(
                len(fields) == 2 and fields[1] == integration_ref, "Unexpected integration branch response"
            )
            base = sha(fields[0])
            self._remote_git(
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "--no-write-fetch-head",
                "--no-auto-maintenance",
                REMOTE,
                base,
            )
            require(
                self.git(self.root, "cat-file", "-t", base).strip() == b"commit",
                "Integration ref does not identify a commit",
            )
            tree = self.git(self.root, "ls-tree", "-r", "-z", base)
            for entry in tree.decode("utf-8").split("\0"):
                if not entry:
                    continue
                metadata, name = entry.split("\t", 1)
                parts = name.casefold().split("/")
                require(
                    metadata.startswith("100")
                    and not PRIVATE_TREE_NAMES.intersection(parts)
                    and Path(name).suffix.casefold() not in PRIVATE_TREE_SUFFIXES,
                    "Integration tree contains a link or private configuration path",
                )
                require(
                    not any(part.startswith(".env") and part != ".env.example" for part in parts),
                    "Integration tree contains an environment file",
                )
            self.git(self.root, "worktree", "add", "-b", ticket.branch, str(path), base)
        self._check_linked_worktree(path)
        self.check_checkout(path, ref, base)
        require(
            not self.git(path, "status", "--porcelain=v1", "--ignored=matching", "-z"),
            "Task worktree is dirty",
        )
        tracked = self.git(path, "ls-files", "-z").decode("utf-8").strip("\0").split("\0")
        baseline = {}
        for name in (*tracked, ".git"):
            item = path / name
            attrs = item.lstat()
            require(
                stat.S_ISREG(attrs.st_mode)
                and attrs.st_nlink == 1
                and not (getattr(attrs, "st_file_attributes", 0) & 0x400),
                "Task baseline contains a link or non-regular file",
            )
            baseline[name] = file_digest(item)
        return base, baseline

    def inspect_files(self, path: Path, ticket: Ticket, baseline: dict[str, bytes]) -> None:
        self._check_worktree_root(path)
        scoped = set(ticket.paths)
        allowed = baseline.keys() | scoped
        directories = {str(parent) for name in allowed for parent in Path(name).parents}
        found = set()

        def fail_walk(error: OSError) -> None:
            raise Blocked("Task worktree contains an unreadable directory") from error

        for current, folders, files in os.walk(path, onerror=fail_walk, followlinks=False):
            for name in folders + files:
                item = Path(current) / name
                attrs = item.lstat()
                require(
                    not stat.S_ISLNK(attrs.st_mode) and not (getattr(attrs, "st_file_attributes", 0) & 0x400),
                    "A task created a link or reparse point",
                )
                relative = item.relative_to(path)
                if stat.S_ISDIR(attrs.st_mode):
                    require(str(relative) in directories, "A task created an unauthorized directory")
                else:
                    key = relative.as_posix()
                    require(
                        stat.S_ISREG(attrs.st_mode) and attrs.st_nlink == 1 and key in allowed,
                        "A task created an unauthorized file or hardlink",
                    )
                    found.add(key)
                    if key not in scoped:
                        require(file_digest(item) == baseline[key], "A task modified an unauthorized file")
        require(baseline.keys() <= found, "A task removed a baseline file")

    def validate_checkout(self, path: Path, ticket: Ticket, base: str, baseline: dict[str, bytes]) -> None:
        self.inspect_files(path, ticket, baseline)
        self.check_checkout(path, task_ref(ticket.branch), base)

    def patch(self, path: Path, ticket: Ticket, base: str, baseline: dict[str, bytes]) -> tuple[str, str]:
        self.validate_checkout(path, ticket, base, baseline)
        indexed = set(self.git(path, "ls-files", "-z", "--", *ticket.paths).decode().split("\0"))
        candidates = [name for name in ticket.paths if name in indexed or (path / name).is_file()]
        require(bool(candidates), "No scoped task files are available")
        for name in candidates:
            item = path / name
            if item.is_file() and (name not in baseline or file_digest(item) != baseline[name]):
                require(item.stat().st_size <= MAX_PATCH, "A changed file exceeds the review limit")
                try:
                    content = item.read_text(encoding="utf-8")
                except UnicodeDecodeError as exc:
                    raise Blocked("A changed file is not UTF-8 text") from exc
                require(
                    not NON_TEXT_CONTROLS.search(content) and not SECRET.search(content),
                    "A changed file resembles a credential or binary",
                )
        self.git(path, "add", "--all", "--", *candidates)
        tree = sha(self.git(path, "write-tree").decode().strip())
        for file in self.changes(path, ticket, base, tree):
            entry = self.git(path, "ls-tree", tree, "--", file)
            require(
                entry.startswith(b"100644 blob "), "Only regular non-executable source files are supported"
            )
        self.git(path, "diff", "--check", base, tree)
        patch = self.git(
            path,
            "diff",
            "--text",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--diff-algorithm=myers",
            "--no-indent-heuristic",
            "--unified=3",
            base,
            tree,
        ).decode("utf-8")
        review_diff_bytes(patch)
        return patch, tree

    def changes(self, path: Path, ticket: Ticket, base: str, tree: str) -> dict[str, str]:
        status = self.git(path, "diff", "--name-status", "-z", "--no-renames", sha(base), sha(tree))
        fields = status.decode("utf-8").strip("\0").split("\0")
        changed = fields[1::2]
        require(
            bool(changed)
            and len(fields) % 2 == 0
            and set(changed) <= set(ticket.paths)
            and set(fields[::2]) <= {"A", "M"},
            "Changes are empty or exceed the authorized file scope",
        )
        return dict(zip(changed, fields[::2], strict=True))

    def seal(self, path: Path, ticket: Ticket, parent: str, tree: str) -> str:
        ref = task_ref(ticket.branch)
        self.check_checkout(path, ref, parent)
        require(self.git(path, "write-tree").decode().strip() == sha(tree), "Task index changed after review")
        head = sha(
            self.git(
                path,
                "commit-tree",
                sha(tree),
                "-p",
                sha(parent),
                "-m",
                f"Address AksharaMD issue #{ticket.number}",
            )
            .decode()
            .strip()
        )
        self.git(path, "update-ref", ref, head, parent)
        return head

    def push(self, ticket: Ticket, head: str, credential: AppCredential) -> None:
        """Push the sealed task branch using the App credential.

        All credential helpers (GCM, etc.) are disabled for this call to
        prevent fallback to personal or administrator authentication.
        """
        require(isinstance(credential, AppCredential), "GitHub App credential is required for publication")
        require(self.credential is credential, "Git transport must use the configured publisher")
        ref = task_ref(ticket.branch)
        sha(head)
        require(
            self.git(self.root, "rev-parse", "--verify", ref).decode().strip() == head,
            "Task branch does not contain the sealed commit",
        )
        self._check_remote_destination()
        require(
            not self._remote_git("ls-remote", "--heads", REMOTE, ref, credential=credential),
            "Task branch already exists remotely",
        )
        self._remote_git(
            "push",
            "--no-follow-tags",
            "--recurse-submodules=no",
            REMOTE,
            f"{head}:{ref}",
            stage="Task branch push",
            credential=credential,
        )
        published = self._remote_git("ls-remote", "--exit-code", "--heads", REMOTE, ref, credential=credential)
        require(published.decode("ascii").splitlines() == [f"{head}\t{ref}"], "Remote task commit differs")

    def remote_task_head(self, branch: str) -> str | None:
        ref = task_ref(branch)
        self._check_remote_destination()
        response = self._remote_git("ls-remote", "--heads", REMOTE, ref)
        if not response:
            return None
        match = re.fullmatch(r"([0-9a-f]{40})\t" + re.escape(ref) + r"\r?\n", response.decode("ascii"))
        require(match is not None, "Unexpected remote task ref response")
        assert match is not None
        return match[1]

    def _check_remote_destination(self) -> None:
        entries = (
            self.git(
                self.root,
                "-c",
                "factory.urlrewrite=guard",
                "config",
                "--null",
                "--get-regexp",
                r"^(factory\.urlrewrite|url\..*\.(insteadof|pushinsteadof))$",
            )
            .decode("utf-8")
            .split("\0")
        )
        for entry in filter(None, entries):
            name, separator, prefix = entry.partition("\n")
            require(bool(separator), "Invalid Git URL rewrite configuration")
            require(
                name == "factory.urlrewrite" or not REMOTE.startswith(prefix),
                "Git task publication destination was rewritten",
            )


def file_digest(path: Path) -> bytes:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").digest()
