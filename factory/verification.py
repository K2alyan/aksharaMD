"""Deterministic verification of reviewed changes in a read-only workspace."""

import shutil
import stat
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .platforms import ExecutionBoundary
from .policy import Blocked, Ticket, require, safe_path
from .process import invoke
from .state import Ledger
from .test_baseline import read, source_compare

FAST_TESTS = ("tests/test_cli.py", "tests/test_compiler.py")
MANDATORY_CHECKS = ("targeted", "lock", "lint", "types", "security", "fast_tests")
MAX_REPORT_BYTES = 4 * 1024 * 1024


def junit_identity(node_id: str) -> tuple[str, str, str]:
    address, bracket, params = node_id.partition("[")
    source, *names = address.split("::")
    classname = ".".join((source.removesuffix(".py").replace("/", "."), *names[:-1]))
    return source, classname, names[-1] + bracket + params


def read_test_report(
    report: Path, required: tuple[str, ...], expected: dict | None = None
) -> dict[str, int]:
    """Require exact approved case identities and outcomes when a baseline is configured."""
    try:
        attrs = report.lstat()
        require(
            stat.S_ISREG(attrs.st_mode)
            and attrs.st_nlink == 1
            and not (getattr(attrs, "st_file_attributes", 0) & 0x400)
            and 0 < attrs.st_size <= MAX_REPORT_BYTES,
            "Invalid verification test report file",
        )
        root = ElementTree.parse(report, forbid_dtd=True).getroot()
    except (OSError, ElementTree.ParseError, DefusedXmlException) as exc:
        raise Blocked("Verification test report is missing or invalid") from exc
    require(root.tag in {"testsuites", "testsuite"}, "Invalid verification test report structure")
    passed: dict[str, int] = {}
    skipped = 0
    observed = set()
    for case in root.iter("testcase"):
        source = case.get("file", "").replace("\\", "/")
        require(source in required, "Verification report contains an unexpected test file")
        require(
            case.find("failure") is None and case.find("error") is None,
            "Verification report contains a failed test",
        )
        omission = case.find("skipped")
        if expected is not None:
            key = source, case.get("classname"), case.get("name")
            require(key not in observed and key in expected, "Unexpected or duplicate verification case")
            observed.add(key)
            outcome = "passed"
            if omission is not None:
                outcome = "xfailed" if omission.get("type") == "pytest.xfail" else "skipped"
            require(outcome == expected[key], f"Unexpected mandatory test outcome in {source}: {outcome}")
        if omission is not None:
            skipped += 1
        else:
            passed[source] = passed.get(source, 0) + 1
    missing = [name for name in required if name not in passed]
    require(not missing, f"No passing verification cases in {', '.join(missing)}")
    require(expected is None or observed == expected.keys(), "Missing approved mandatory verification cases")
    return {"passed": sum(passed.values()), "skipped": skipped}


def expected_cases(baseline: dict, paths: tuple[str, ...], collected: list[str] | None = None) -> dict:
    cases = {}
    for node in baseline["node_ids"]:
        if node.split("::", 1)[0] not in paths:
            continue
        identity = junit_identity(node)
        require(identity not in cases, "Ambiguous mandatory test identity")
        outcome = baseline.get("results", {}).get(node, {}).get("outcome", "passed")
        require(outcome in {"passed", "skipped", "xfailed"}, "Unapproved mandatory test baseline outcome")
        cases[identity] = outcome
    if collected is not None:
        current = [junit_identity(node) for node in collected]
        require(len(set(current)) == len(current), "Duplicate mandatory test collection identity")
        require(set(cases) <= set(current), "Approved mandatory test IDs were excluded from collection")
        for identity in current:
            cases.setdefault(identity, "passed")
    require({identity[0] for identity in cases} == set(paths), "Mandatory test file lacks approved case IDs")
    return cases


class Verification:
    def __init__(self, boundary: ExecutionBoundary, ledger: Ledger, test_baseline: Path | None = None):
        self.boundary, self.ledger = boundary, ledger
        self.test_baseline = test_baseline
        uv = shutil.which("uv.exe") or shutil.which("uv")
        if uv is None:
            raise Blocked("uv is required for verification")
        self.uv = uv

    @staticmethod
    def probe_tools(boundary: ExecutionBoundary, directory: Path) -> None:
        """Check that the actual verifier executables can run under MXC."""
        workspace = directory / "verification-tool-workspace"
        scratch = directory / "verification-tool-scratch"
        workspace.mkdir()
        scratch.mkdir()
        uv = shutil.which("uv.exe") or shutil.which("uv")
        if uv is None:
            raise Blocked("uv is required for verification")
        canary = workspace / "test_factory_canary.py"
        canary.write_text(
            "import ssl\n\ndef test_ssl_runtime():\n    assert ssl.OPENSSL_VERSION\n", encoding="utf-8"
        )
        commands = {
            "uv": (uv, "--version"),
            **{name: (boundary.python, "-B", "-m", name, "--version") for name in ("ruff", "mypy", "bandit")},
            "pytest": (
                boundary.python,
                "-B",
                "-m",
                "pytest",
                canary.name,
                "-q",
                "-p",
                "no:cacheprovider",
                "--basetemp",
                str(scratch / "pytest"),
            ),
        }
        failed = []
        for name, args in commands.items():
            try:
                result = invoke(
                    boundary.command(workspace, *args, scratch=scratch),
                    directory,
                    timeout=15,
                    offline=True,
                    scratch=scratch,
                    stage=f"Isolated {name} preflight",
                    check=False,
                )
                if result.returncode != 0:
                    failed.append(f"{name} (exit {result.returncode})")
            except Blocked:
                failed.append(name)
        require(not failed, f"Mandatory verification tools failed under MXC: {', '.join(failed)}")

    def run(self, ticket: Ticket, path: Path, remaining: Callable[[], int]) -> dict[str, dict]:
        baseline = None
        try:
            require(path.is_dir() and path.resolve(strict=True) == path, "Invalid verification workspace")
            if self.test_baseline is not None:
                try:
                    baseline = read(self.test_baseline)
                    failures = source_compare(baseline, path, product_only=True)
                except (OSError, ValueError, SyntaxError, KeyError, TypeError) as exc:
                    raise Blocked(
                        "Test regression baseline or candidate test sources could not be verified"
                    ) from exc
                require(not failures, f"Test regression baseline failed: {failures[0] if failures else ''}")
                self.ledger.event(
                    ticket.number, "verification", {"check": "test_baseline", "status": "passed", "exit": 0}
                )
            require(bool(ticket.tests), "No mandatory targeted tests were configured")
            for name in (*ticket.tests, *FAST_TESTS):
                require(
                    safe_path(name) and name.startswith("tests/test_") and name.endswith(".py"),
                    "Invalid mandatory test path",
                )
                require((path / name).is_file(), f"Missing mandatory test file: {name}")
        except Blocked as exc:
            self.ledger.event(
                ticket.number, "verification", {"check": "preflight", "status": "failed", "failure": str(exc)}
            )
            raise

        temporary = TemporaryDirectory(
            prefix="verify-", dir=self.ledger.directory, ignore_cleanup_errors=True
        )
        scratch_root = Path(temporary.name)
        results = {}
        try:
            python = self.boundary.python

            def pytest_args(name: str, paths: tuple[str, ...]) -> tuple[str, ...]:
                scratch = scratch_root / name
                return (
                    python,
                    "-B",
                    "-m",
                    "pytest",
                    *paths,
                    "-q",
                    "--tb=short",
                    "-p",
                    "no:cacheprovider",
                    "-o",
                    "junit_family=xunit1",
                    f"--junitxml={scratch / (name + '.xml')}",
                    "--basetemp",
                    str(scratch / "pytest"),
                )

            for name, args, tests in (
                ("targeted", pytest_args("targeted", ticket.tests), ticket.tests),
                (
                    "lock",
                    (
                        self.uv,
                        "lock",
                        "--check",
                        "--offline",
                        "--python",
                        python,
                        "--cache-dir",
                        str(scratch_root / "lock" / "uv"),
                    ),
                    (),
                ),
                (
                    "lint",
                    (
                        python,
                        "-B",
                        "-m",
                        "ruff",
                        "check",
                        "--no-cache",
                        "--no-respect-gitignore",
                        "aksharamd/",
                        "tests/",
                        "benchmarks/",
                    ),
                    (),
                ),
                (
                    "types",
                    (
                        python,
                        "-B",
                        "-m",
                        "mypy",
                        "aksharamd/",
                        "--ignore-missing-imports",
                        "--no-error-summary",
                        "--cache-dir",
                        str(scratch_root / "types" / "mypy"),
                    ),
                    (),
                ),
                (
                    "security",
                    (python, "-B", "-m", "bandit", "-r", "aksharamd/", "benchmarks/", "-ll", "-q"),
                    (),
                ),
                ("fast_tests", pytest_args("fast_tests", FAST_TESTS), FAST_TESTS),
            ):
                scratch = scratch_root / name
                scratch.mkdir()
                results[name] = self._check(ticket.number, path, scratch, name, args, tests, remaining, baseline)
            return results
        finally:
            temporary.cleanup()
            if scratch_root.exists():
                time.sleep(0.25)
                temporary.cleanup()
            if scratch_root.exists():
                self.ledger.event(
                    ticket.number,
                    "verification",
                    {
                        "check": "cleanup",
                        "status": "deferred",
                        "failure": "Verification scratch files remain locked",
                    },
                )

    def _check(
        self,
        issue: int,
        path: Path,
        scratch: Path,
        name: str,
        args: tuple[str, ...],
        tests: tuple[str, ...],
        remaining: Callable[[], int],
        baseline: dict | None = None,
    ) -> dict:
        command = [
            "uv" if name == "lock" else "python",
            *(
                arg.replace(str(scratch), "<scratch>").replace(self.boundary.python, "<python>")
                for arg in args[1:]
            ),
        ]
        self.ledger.event(issue, "verification", {"check": name, "status": "started", "command": command})
        started = time.monotonic()
        details: dict = {"check": name, "exit": None, "status": "interrupted"}
        try:
            expected = None
            if tests and baseline is not None:
                collect_args = (
                    self.boundary.python, "-B", "-m", "pytest", *tests, "--collect-only", "-q",
                    "-o", "addopts=", "-p", "no:cacheprovider", "--basetemp", str(scratch / "collect"),
                )
                collected = invoke(
                    self.boundary.command(path, *collect_args, scratch=scratch), scratch,
                    timeout=remaining(), offline=True, scratch=scratch, stage=f"Collect mandatory {name} cases",
                )
                nodes = [
                    line for line in collected.stdout.decode("utf-8").splitlines()
                    if line.split("::", 1)[0] in tests and "::" in line
                ]
                expected = expected_cases(baseline, tests, nodes)
            result = invoke(
                self.boundary.command(path, *args, scratch=scratch),
                scratch,
                timeout=remaining(),
                offline=True,
                scratch=scratch,
                stage=f"Verification {name}",
                check=False,
            )
            details["exit"] = result.returncode
            require(result.returncode == 0, f"Verification {name} failed with exit {result.returncode}")
            if tests:
                details.update(read_test_report(scratch / f"{name}.xml", tests, expected))
            details["status"] = "passed"
        except Blocked as exc:
            details.update(status="failed", failure=str(exc))
            raise
        finally:
            details["duration_ms"] = round((time.monotonic() - started) * 1000)
            self.ledger.event(issue, "verification", details)
        return details
