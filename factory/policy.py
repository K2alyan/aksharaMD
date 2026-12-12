"""Settings and maintainer-approved authorization for unattended work."""

import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter
from pathlib import Path, PurePosixPath


class GovernanceMode(StrEnum):
    """Repository governance model, version-controlled in config.toml.

    solo_maintainer: zero GitHub approving reviews required; human-controlled
        merging, independent AI review, and deterministic verification are
        still mandatory.  Administrator bypass is prohibited.
    team: at least one independent human approval and stale-review dismissal
        are required in addition to all solo_maintainer invariants.
    """

    solo_maintainer = "solo_maintainer"
    team = "team"


GOVERNANCE_MODES: frozenset[str] = frozenset(m.value for m in GovernanceMode)

REPOSITORY = "K2alyan/aksharaMD"
BASE = "develop"
ELIGIBLE_LABEL = "factory:eligible"
MAX_PATCH = 120_000
NON_TEXT_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]")
SEVERITIES = ("critical", "high", "medium", "low")
FINDING_FIELDS = ("severity", "file", "location", "explanation", "correction")
PRIORITY_STREAMS = {
    "backlog_and_technical_debt": ("bug", "debt", "regression"),
    "new_features": ("feature",),
    "parsing_accuracy_and_reliability": ("parsing", "extraction", "evaluation"),
}
STREAMS = frozenset(stream for streams in PRIORITY_STREAMS.values() for stream in streams)
FIXED_SAFETY = {
    "protected_branches": {"main", BASE},
    "forbidden_git_operations": {"push --force", "reset --hard", "branch -D", "clean -xfd"},
    "human_approval_required_for": {
        "merge",
        "release",
        "deployment",
        "repository_settings",
        "secrets_or_credentials",
        "breaking_api_changes",
        "security_policy_exceptions",
        "ambiguous_product_decisions",
    },
}
WORKFLOW_GATES = {
    "require_issue_acceptance_criteria",
    "require_independent_review",
    "require_clean_worktree",
    "require_local_checks_before_pr",
    "require_ci_success_before_merge",
}
FORBIDDEN_LABELS = {"blocked", "security", "breaking-change", "needs-decision", "do-not-factory"}
SECRET = re.compile(
    r"gh[pousr]_[\w]{12,}|github_pat_[\w]{12,}|sk-(?:ant-)?[\w-]{16,}|"
    r"AKIA[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?i:bearer\s+[a-z0-9._-]{16,}|(?:password|api[_-]?key|secret|token)\s*[:=]\s*[\"'][^\s\"']{12,})"
)
SENSITIVE_PARTS = {
    ".git",
    ".github",
    ".aws",
    ".claude",
    ".codex",
    ".agents",
    ".mcp.json",
    ".gitmodules",
    ".gitignore",
    ".gitattributes",
    "agents.md",
    "claude.md",
    "security.md",
    "conftest.py",
}


class Blocked(RuntimeError):
    """A task or operation must stop for an operator."""


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise Blocked(reason)


def review_diff_bytes(patch: str) -> bytes:
    data = patch.encode("utf-8")
    require(
        bool(patch.strip())
        and len(data) <= MAX_PATCH
        and not NON_TEXT_CONTROLS.search(patch)
        and not SECRET.search(patch),
        "Diff is empty, exceeds the review limit, or resembles a credential or binary",
    )
    return data


def validate_findings(findings: object, paths: tuple[str, ...]) -> list[dict[str, str]]:
    if not isinstance(findings, list) or len(findings) > 20:
        raise Blocked("Invalid review findings")
    for item in findings:
        require(
            isinstance(item, dict)
            and item.keys() == set(FINDING_FIELDS)
            and all(
                isinstance(value, str)
                and value.strip()
                and len(value) <= 1000
                and "\x00" not in value
                and not SECRET.search(value)
                for value in item.values()
            )
            and item["severity"] in SEVERITIES
            and item["file"] in paths,
            "Invalid or sensitive review finding",
        )
    return findings


def safe_path(value: str) -> bool:
    path = PurePosixPath(value)
    parts = tuple(part.casefold() for part in path.parts)
    return (
        len(parts) >= 2
        and parts[0] in {"tests", "aksharamd", "docs"}
        and path.as_posix() == value
        and all(
            re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
            and not part.endswith(".")
            and part not in SENSITIVE_PARTS
            and not re.fullmatch(r"(?:aux|nul|prn|con|com[0-9]|lpt[0-9])(?:\..*)?", part)
            for part in parts
        )
        and path.suffix in {".py", ".md", ".txt", ".json"}
    )


@dataclass(frozen=True)
class AppConfig:
    """Non-secret GitHub App configuration, suitable for version control."""

    app_id: int
    installation_id: int
    key_file: Path


@dataclass(frozen=True)
class Ticket:
    number: int
    stream: str
    priority: int
    paths: tuple[str, ...]
    criteria: tuple[str, ...]
    tests: tuple[str, ...]
    dependencies: tuple[int, ...]
    snapshot: str
    pilot: bool
    hold: str = ""

    @property
    def branch(self) -> str:
        return f"factory/issue-{self.number}"


@dataclass(frozen=True)
class Config:
    parallel: int
    correction_cycles: int
    timeout_seconds: int
    poll_seconds: int
    tickets: dict[int, Ticket]
    enabled_streams: frozenset[str] = STREAMS
    governance_mode: GovernanceMode = GovernanceMode.solo_maintainer
    app_config: AppConfig | None = None


def issue_snapshot(issue: dict, comments: list[dict]) -> str:
    payload = [issue["title"], issue["body"] or "", [item["body"] or "" for item in comments]]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


def eligible(ticket: Ticket, issue: dict, comments: list[dict], closed: set[int]) -> str | None:
    labels = {label["name"].casefold() for label in issue["labels"]}
    if issue["state"] != "open" or issue["assignees"] or "pull_request" in issue:
        return "Issue is closed, assigned, or a pull request"
    if labels & FORBIDDEN_LABELS or (not ticket.pilot and ELIGIBLE_LABEL not in labels):
        return "Issue labels do not authorize unattended work"
    if issue_snapshot(issue, comments) != ticket.snapshot:
        return "Issue text or comments changed since the approved scope was recorded"
    remaining = [f"#{number}" for number in ticket.dependencies if number not in closed]
    if remaining:
        return f"Unfinished prerequisite issues ({', '.join(remaining)})"
    return ticket.hold or None


def priority_score(impact: int, severity: int, risk: int, effort: int, scope: int) -> int:
    return 5 * impact + 4 * severity - 3 * risk - 2 * effort - scope


def check_fields(value: object, section: str, required: set[str], optional: tuple[str, ...] = ()) -> None:
    if not isinstance(value, dict):
        raise Blocked(f"{section} must be a TOML table")
    missing = required - value.keys()
    require(not missing, f"{section} is missing {', '.join(sorted(missing))}")
    require(value.keys() <= required.union(optional), f"{section} contains unknown settings")


def load_config(path: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        check_fields(
            raw, "Configuration", {"factory", "agents", "workflow", "priorities", "safety"}, ("tickets",)
        )
        base = raw["factory"]
        check_fields(
            base,
            "[factory]",
            {
                "repository",
                "base_branch",
                "shell",
                "max_parallel_tasks",
                "max_review_fix_cycles",
                "task_timeout_minutes",
                "poll_seconds",
                "create_draft_prs",
                "auto_merge",
                "auto_publish",
                "governance_mode",
            },
            ("app_id", "app_installation_id", "app_key_file"),
        )
        require(
            base["repository"] == REPOSITORY and base["base_branch"] == BASE, "Invalid repository or base"
        )
        require(base["shell"] == "powershell", "PowerShell is required")
        for key, expected in {"create_draft_prs": True, "auto_merge": False, "auto_publish": False}.items():
            require(base[key] is expected, f"Invalid {key} policy")
        require(raw["agents"] == {"builder": "codex", "reviewer": "claude"}, "Invalid agent configuration")
        check_fields(raw["safety"], "[safety]", set(FIXED_SAFETY))
        for key, required_values in FIXED_SAFETY.items():
            value = raw["safety"][key]
            require(
                isinstance(value, list)
                and len(value) == len(required_values)
                and all(isinstance(item, str) for item in value)
                and set(value) == required_values,
                f"Invalid {key} policy",
            )
        check_fields(raw["workflow"], "[workflow]", WORKFLOW_GATES | {"source_of_truth"})
        require(raw["workflow"]["source_of_truth"] == "github_issues", "GitHub issues are required")
        for key in sorted(WORKFLOW_GATES):
            require(raw["workflow"][key] is True, f"Invalid {key} policy")
        priorities = raw["priorities"]
        check_fields(priorities, "[priorities]", set(PRIORITY_STREAMS))
        for key in PRIORITY_STREAMS:
            require(type(priorities[key]) is bool, f"[priorities].{key} must be a boolean")
        enabled_streams = frozenset(
            stream for key, streams in PRIORITY_STREAMS.items() if priorities[key] for stream in streams
        )

        def integer(table: dict, key: str, minimum: int, maximum: int) -> int:
            value = table[key]
            require(type(value) is int and minimum <= value <= maximum, f"Invalid {key}")
            return value

        tickets = {}
        entries = raw.get("tickets", [])
        require(isinstance(entries, list), "Tickets must be a TOML array of tables")
        for entry in entries:
            check_fields(
                entry,
                "Ticket",
                {
                    "number",
                    "stream",
                    "paths",
                    "tests",
                    "criteria",
                    "snapshot",
                    "impact",
                    "severity",
                    "risk",
                    "effort",
                },
                ("dependencies", "pilot", "hold"),
            )
            number = integer(entry, "number", 1, 2**31 - 1)
            require(number not in tickets, "Duplicate issue configuration")
            require(isinstance(entry["stream"], str) and entry["stream"] in STREAMS, "Invalid issue stream")
            paths, tests, criteria = (entry[name] for name in ("paths", "tests", "criteria"))
            require(
                all(isinstance(value, list) and value for value in (paths, tests, criteria)),
                "Missing issue scope",
            )
            require(
                all(isinstance(p, str) and safe_path(p) for p in paths),
                "Issue scope includes a forbidden path",
            )
            require(
                all(
                    isinstance(p, str) and safe_path(p) and p.startswith("tests/test_") and p.endswith(".py")
                    for p in tests
                ),
                "Invalid targeted tests",
            )
            require(len({path.casefold() for path in paths}) == len(paths), "Duplicate scoped paths")
            require(len({path.casefold() for path in tests}) == len(tests), "Duplicate targeted tests")
            require(
                all(
                    isinstance(item, str)
                    and bool(item.strip())
                    and len(item) <= 1500
                    and not SECRET.search(item)
                    for item in criteria
                ),
                "Invalid acceptance criteria",
            )
            dependencies = entry.get("dependencies", [])
            require(
                isinstance(dependencies, list)
                and all(type(n) is int and 1 <= n <= 2**31 - 1 and n != number for n in dependencies)
                and len(set(dependencies)) == len(dependencies),
                "Invalid issue dependencies",
            )
            pilot = entry.get("pilot", False)
            require(type(pilot) is bool and (not pilot or number == 219), "Unknown pilot authorization")
            snapshot = entry["snapshot"]
            require(
                isinstance(snapshot, str) and bool(re.fullmatch(r"[0-9a-f]{64}", snapshot)),
                "Invalid issue snapshot",
            )
            hold = entry.get("hold", "")
            require(
                isinstance(hold, str) and len(hold) <= 500 and not SECRET.search(hold), "Invalid hold reason"
            )
            impact = integer(entry, "impact", 1, 5)
            severity = integer(entry, "severity", 1, 5)
            risk = integer(entry, "risk", 1, 5)
            effort = integer(entry, "effort", 1, 5)
            priority = priority_score(impact, severity, risk, effort, len(paths))
            tickets[number] = Ticket(
                number,
                entry["stream"],
                priority,
                tuple(paths),
                tuple(criteria),
                tuple(tests),
                tuple(dependencies),
                snapshot,
                pilot,
                hold,
            )
        try:
            TopologicalSorter({number: ticket.dependencies for number, ticket in tickets.items()}).prepare()
        except CycleError as exc:
            raise Blocked("Configured issue dependencies contain a cycle") from exc
        raw_mode = base["governance_mode"]
        require(
            isinstance(raw_mode, str) and raw_mode in GOVERNANCE_MODES,
            f"governance_mode must be one of: {', '.join(sorted(GOVERNANCE_MODES))}",
        )
        app_id = base.get("app_id")
        app_installation_id = base.get("app_installation_id")
        app_key_file = base.get("app_key_file")
        # Key file path may live outside the tracked config — accept it from an env var
        # so app_id and app_installation_id can be committed without machine-specific paths.
        if app_key_file is None and (app_id is not None or app_installation_id is not None):
            env_path = os.environ.get("AKSHARA_FACTORY_KEY_FILE", "").strip()
            if env_path:
                app_key_file = env_path
        app_fields_set = sum(x is not None for x in (app_id, app_installation_id, app_key_file))
        app_config: AppConfig | None = None
        if app_fields_set > 0:
            require(
                app_fields_set == 3,
                "app_id, app_installation_id, and app_key_file must all be configured together",
            )
            require(type(app_id) is int and app_id > 0, "app_id must be a positive integer")
            require(
                type(app_installation_id) is int and app_installation_id > 0,
                "app_installation_id must be a positive integer",
            )
            require(
                isinstance(app_key_file, str) and bool(app_key_file.strip()),
                "app_key_file must be a non-empty path string",
            )
            key_path = Path(app_key_file).expanduser()
            require(key_path.is_absolute(), "app_key_file must resolve to an absolute path")
            app_config = AppConfig(app_id, app_installation_id, key_path)
        return Config(
            integer(base, "max_parallel_tasks", 1, 2),
            integer(base, "max_review_fix_cycles", 0, 2),
            60 * integer(base, "task_timeout_minutes", 1, 180),
            integer(base, "poll_seconds", 10, 3600),
            tickets,
            enabled_streams,
            GovernanceMode(raw_mode),
            app_config,
        )
    except OSError as exc:
        raise Blocked("Factory configuration file could not be read") from exc
    except (tomllib.TOMLDecodeError, UnicodeError) as exc:
        raise Blocked("Factory configuration must be valid UTF-8 TOML") from exc
