"""Command line for the local, foreground AksharaMD factory."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import sysconfig
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from . import infra_cli
from .adapters import GitHub, Repository
from .app_credential import AppCredential
from .claude import ClaudeReviewer, require_subscription
from .codex import CodexBuilder
from .planner import plan
from .platforms import ExecutionBoundary, host_boundary
from .policy import Blocked, Config, load_config, require
from .process import invoke, limit_subprocesses, native_cli
from .recovery import poll_publications, release_unpublished
from .reporting import redact_text, report
from .resources import toolchain
from .scheduler import Scheduler
from .shutdown import ShutdownEvent, console_shutdown, stopping, wait_for_stop
from .state import Ledger
from .test_baseline import require_operational_baseline
from .verification import Verification
from .workflow import Agents, Workflow

ROOT = Path(__file__).resolve().parents[1]
CHROMA_EXCEPTION_EXPIRY = datetime.fromisoformat("2027-01-07T21:42:22+00:00").timestamp()
CHROMA_EXCEPTION_LOCK = "b58103e2afc3a1b4d851ce32d18a99ce2591600a7954322fc822a04b0ca2ede5"
CHROMA_EXCEPTION_DISTRIBUTIONS = "134c43cc7540c652c294c368abae148614123a846c3942288471b7d6c91806dc"


def state_directory() -> Path:
    default = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "state"))
    folder = Path(os.environ.get("AKSHARA_FACTORY_STATE", default / "AksharaMD" / "factory")).resolve()
    require(
        not folder.is_relative_to(ROOT) and not ROOT.is_relative_to(folder),
        "Factory state must be outside the repository",
    )
    return folder


def print_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=True), flush=True)


def model_check(codex: str, claude: str) -> dict:
    with TemporaryDirectory(prefix="factory-model-check-") as temp:
        directory = Path(temp)
        require_subscription(claude, directory)
        builder = CodexBuilder(codex, directory).probe()
        reviewer = ClaudeReviewer(claude, directory).probe()
    require(reviewer["verdict"] == "approve", "Claude model availability canary did not approve")
    return {"builder": builder["model"], "reviewer": reviewer["model"]}


def require_core_runtime() -> None:
    for distribution, module in (("marker-pdf", "marker"), ("indra-ocr", "indra_ocr"), ("surya-ocr", "surya")):
        message = f"Optional vision package {distribution} is outside the core factory runtime"
        try:
            importlib.metadata.version(distribution)
        except importlib.metadata.PackageNotFoundError:
            require(module not in sys.modules and importlib.util.find_spec(module) is None, message)
        else:
            raise Blocked(message)


def require_chroma_exception() -> None:
    require(time.time() < CHROMA_EXCEPTION_EXPIRY, "The core ChromaDB exception has expired")
    message = "The ChromaDB exception requires the approved Windows CPython 3.12.16 locked core runtime"
    require(
        sys.implementation.name == "cpython" and sys.version_info[:3] == (3, 12, 16)
        and sysconfig.get_platform() == "win-amd64" and sys.prefix != sys.base_prefix,
        message,
    )
    try:
        chroma = importlib.metadata.version("chromadb")
    except importlib.metadata.PackageNotFoundError as exc:
        raise Blocked(message) from exc
    lock = (ROOT / "uv.lock").read_bytes().replace(b"\r\n", b"\n")
    require(chroma == "1.5.9" and hashlib.sha256(lock).hexdigest() == CHROMA_EXCEPTION_LOCK, message)
    installed = sorted(
        (re.sub(r"[-_.]+", "-", item.metadata["Name"]).casefold(), item.version)
        for item in importlib.metadata.distributions()
    )
    manifest = json.dumps(installed, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    require(
        hashlib.sha256(manifest).hexdigest() == CHROMA_EXCEPTION_DISTRIBUTIONS,
        "Installed distributions differ from the approved locked core deployment",
    )


def doctor() -> tuple[str, str, ExecutionBoundary]:
    require(os.name == "nt" and sys.version_info >= (3, 12), "Native Windows and Python 3.12+ are required")
    require_core_runtime()
    codex = native_cli("codex")
    claude = native_cli("claude")
    required = toolchain()["required"]
    codex_version, claude_version = required["codex"], required["claude"]
    for exe, expected in ((codex, f"codex-cli {codex_version}".encode()), (claude, claude_version.encode())):
        version = invoke([exe, "--version"], ROOT, stage="Agent version check").stdout
        require(
            bool(re.search(rb"(?<![\d.])" + re.escape(expected) + rb"(?![\d.])", version)),
            "Installed agent version differs from the verified version",
        )
    for exe, args, flags in (
        (
            codex,
            ["exec", "--help"],
            (
                b"--json",
                b"--ignore-rules",
                b"--ignore-user-config",
                b"--ephemeral",
                b"--strict-config",
                b"--disable",
                b"--output-schema",
                b"--cd",
            ),
        ),
        (codex, ["sandbox", "--help"], (b"--permission-profile", b"--include-managed-config")),
        (
            claude,
            ["--help"],
            (
                b"--print",
                b"--output-format",
                b"--input-format",
                b"--tools",
                b"--json-schema",
                b"--setting-sources",
                b"--strict-mcp-config",
                b"--mcp-config",
                b"--no-chrome",
                b"--no-session-persistence",
                b"--disable-slash-commands",
                b"--permission-mode",
                b"--settings",
                b"--system-prompt",
                b"--model",
                b"--effort",
            ),
        ),
    ):
        help_text = invoke([exe, *args], ROOT, stage="Agent flag check").stdout
        require(all(flag in help_text for flag in flags), "Installed agent is missing a required flag")
    for cmd in ("git.exe", "gh.exe", "uv.exe", "pwsh.exe"):
        require(bool(shutil.which(cmd)), f"{cmd} is required")
    boundary = host_boundary(codex)
    with TemporaryDirectory(prefix="akshara-doctor-") as temp:
        boundary.probe(Path(temp))
        Verification.probe_tools(boundary, Path(temp))
    print_json(
        {
            "platform": "Windows",
            "python": sys.version.split()[0],
            "codex": codex_version,
            "claude": claude_version,
            "isolation": "MXC filesystem, metadata, environment and loopback probes passed",
            "verification_tools": "uv, Ruff, mypy, Bandit, and a synthetic pytest test passed under MXC",
        }
    )
    return codex, claude, boundary


def execute(
    config: Config,
    ledger: Ledger,
    github: GitHub,
    credential: AppCredential | None,
    specific: int | None,
) -> int:
    require_core_runtime()
    require_chroma_exception()
    require(credential is not None, "A configured GitHub App is required before execution")
    if specific is not None:
        preview = plan(config, github, ledger, specific)[0]
        require(preview["eligible"], preview["reason"])
    github.require_publisher_policy()
    github.require_protected_branches(config.governance_mode)
    require_operational_baseline(ROOT)
    cancelled = ShutdownEvent(deadline=CHROMA_EXCEPTION_EXPIRY)
    with ledger.coordinator(), console_shutdown(cancelled), limit_subprocesses(CHROMA_EXCEPTION_EXPIRY):
        require_chroma_exception()
        ledger.stop_file.unlink(missing_ok=True)
        ledger.recover()
        if stopping(cancelled, ledger.stop_file):
            return 130 if cancelled.interrupted else int(specific is not None)
        codex, claude, boundary = doctor()
        print_json({"model_availability": model_check(codex, claude)})
        if stopping(cancelled, ledger.stop_file):
            return 130 if cancelled.interrupted else int(specific is not None)
        hooks = ledger.directory / "empty-hooks"
        worktrees = ledger.directory / "worktrees"
        for directory in (hooks, worktrees):
            directory.mkdir(exist_ok=True)
            require(
                directory.resolve() == directory, "Factory directory resolves outside its expected location"
            )
        require(not any(hooks.iterdir()), "The disabled Git hooks directory must be empty")
        workflow = Workflow(
            config,
            ledger,
            github,
            Repository(ROOT, hooks, worktrees, credential),
            Agents(codex, claude, hooks),
            Verification(boundary, ledger, ROOT / "factory" / "test-baseline.json"),
            cancelled,
            credential,
        )
        if specific is not None:
            ticket = config.tickets[specific]
            path = worktrees / str(specific)
            if stopping(cancelled, ledger.stop_file):
                return 130 if cancelled.interrupted else 1
            require(
                ledger.claim(ticket, path, config.parallel),
                "Issue already claimed or overlaps an active task",
            )
            workflow.run(ticket, path)
            row = next(row for row in ledger.list() if row["issue"] == specific)
            while row["status"] == "ci_pending" and not stopping(cancelled, ledger.stop_file):
                workflow.poll_ci(specific)
                row = next(row for row in ledger.list() if row["issue"] == specific)
                if row["status"] == "ci_pending":
                    wait_for_stop(cancelled, ledger.stop_file, config.poll_seconds)
            print_json(row)
            if cancelled.interrupted:
                return 130
            return 0 if row["status"] == "ci_passed" else 1
        Scheduler(config, ledger, github, workflow, worktrees, cancelled).run()
        return 130 if cancelled.interrupted else 0


def main() -> int:
    from . import test_baseline

    parser = argparse.ArgumentParser(prog="python -m factory", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("core-check", help="Verify the factory runtime excludes optional vision packages.")
    sub.add_parser("doctor", help="Check the Windows host, agent CLIs, and MXC isolation.")
    sub.add_parser("models", help="Run synthetic model entitlement canaries through the existing CLI subscriptions.")
    sub.add_parser("publisher-check", help="Verify configured App identity and protected-ref policy without writes.")
    test_baseline.cli(sub.add_parser("tests", help="Capture and compare test evidence."))
    infra_cli.cli(sub.add_parser("infra", help="Manage offline factory infrastructure."))
    status = sub.add_parser("status", help="Show tasks and PR status from the local ledger.")
    status.add_argument("--issue", type=int, help="Show one task and its recorded event history.")
    logs = sub.add_parser("logs", help="Read task events as JSON Lines.")
    logs.add_argument("--issue", type=int, help="Limit events to one GitHub issue.")
    logs.add_argument("--after", type=int, default=0, help="Start after this event ID.")
    logs.add_argument("--limit", type=int, default=100, help="Maximum events to return, from 1 to 1000.")
    summary = sub.add_parser("report", help="Summarize tasks, review usage, verification, and CI as JSON.")
    summary.add_argument("--issue", type=int, help="Limit the summary to one GitHub issue.")
    sub.add_parser("start", help="Start the continuous scheduler in the foreground.")
    sub.add_parser("stop", help="Ask the scheduler to stop at a safe stage boundary.")
    recover = sub.add_parser("recover", help="Reconcile interrupted tasks and refresh saved PR status.")
    recover.add_argument("--issue", type=int, help="Reconcile only this recorded issue.")
    recover.add_argument("--release-unpublished", action="store_true",
                         help="Release a stopped reservation after checking the remote ref and PRs.")
    sub.add_parser("plan", help="Preview priorities and eligibility without claiming tasks.").add_argument(
        "--issue", type=int, help="Show the plan or scope fingerprint for one GitHub issue."
    )
    run = sub.add_parser("run", help="Run one approved issue through verification and draft PR creation.")
    run.add_argument("--issue", type=int, required=True, help="GitHub issue number.")
    run.add_argument(
        "--dry-run", action="store_true", help="Preview the issue without claiming or modifying it."
    )
    args = parser.parse_args()
    try:
        if args.command == "core-check":
            require_core_runtime()
            print_json({"optional_vision": "unavailable", "python": sys.version.split()[0]})
            return 0
        if args.command == "tests":
            return test_baseline.run_cli(args, ROOT)
        if args.command == "models":
            print_json(model_check(native_cli("codex"), native_cli("claude")))
            return 0
        ledger = Ledger(state_directory())
        if args.command == "infra":
            print_json(infra_cli.run(args, ROOT, ledger))
            return 0
        issue = getattr(args, "issue", None)
        require(issue is None or 1 <= issue <= 2**31 - 1, "Issue number is outside the supported range")
        if args.command == "doctor":
            load_config(ROOT / "factory" / "config.toml")
            doctor()
        elif args.command == "status":
            print_json(ledger.list() if issue is None else ledger.detail(issue))
        elif args.command == "logs":
            for event in ledger.events(issue, after=args.after, limit=args.limit):
                print(json.dumps(event, ensure_ascii=True), flush=True)
        elif args.command == "report":
            print_json(report(ledger, issue))
        elif args.command == "stop":
            if ledger.directory.is_dir():
                ledger.stop_file.touch()
            print("Stop requested. In-flight commands may finish before the coordinator exits.")
        elif args.command == "recover":
            require(not args.release_unpublished or issue is not None, "Reservation release requires --issue")
            github = GitHub(ROOT)
            with ledger.coordinator():
                ledger.recover(issue)
                failures = poll_publications(ledger, github, issue)
                if args.release_unpublished:
                    assert issue is not None
                    require(not failures, "Publication observation failed")
                    release_unpublished(
                        ledger, github,
                        Repository(ROOT, ledger.directory / "empty-hooks", ledger.directory / "worktrees"),
                        issue,
                    )
                print_json([row for row in ledger.list() if issue is None or row["issue"] == issue])
                return int(failures > 0)
        else:
            config = load_config(ROOT / "factory" / "config.toml")
            credential: AppCredential | None = None
            if config.app_config is not None:
                credential = AppCredential(config.app_config, ROOT)
            github = GitHub(ROOT, credential=credential)
            if args.command == "publisher-check":
                require(credential is not None, "publisher-check requires App credentials in config or AKSHARA_FACTORY_KEY_FILE")
                assert credential is not None
                github.require_publisher_policy()
                github.require_protected_branches(config.governance_mode)
                print_json({
                    "publisher": "verified App installation",
                    "branch_policy": "verified",
                })
            elif args.command == "plan" or (args.command == "run" and args.dry_run):
                print_json(plan(config, github, ledger, issue))
            else:
                return execute(config, ledger, github, credential, issue)
        return 0
    except (Blocked, OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        message = redact_text(str(exc)) if isinstance(exc, Blocked) else type(exc).__name__
        print(f"Factory blocked: {message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
