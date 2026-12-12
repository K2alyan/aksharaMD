"""Test inventory, execution evidence, and maintainer-owned regression policy."""

import argparse
import ast
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from collections import Counter
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .policy import require
from .process import local_git_read

SUITES = ("factory-unit", "factory-integration", "product", "science", "cybersecurity", "release")
BASELINE = Path("factory/test-baseline.json")
DISCOVERY = (
    "pyproject.toml",
    "pytest.ini",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "tox.ini",
    "setup.cfg",
)
OUTCOMES = ("passed", "failed", "skipped", "deselected", "xfailed", "xpassed")
PERFORMANCE_CASE = (
    "tests/test_parsers/test_layout_complexity.py"
    "::test_extraction_runtime_under_50ms_on_100_page_synthetic"
)


def suite(node: str) -> str:
    path = node.split("::", 1)[0].casefold()
    if path == "tests/test_factory_workflow.py":
        return "factory-integration"
    if path.startswith("tests/test_factory"):
        return "factory-unit"
    if any(key in path for key in ("security", "adversar", "firewall", "allowlist", "hygiene", "isolation")):
        return "cybersecurity"
    if any(key in path for key in ("benchmark", "eval", "calibration", "quality_gate", "study_freeze")):
        return "science"
    return "product"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def policy_files(root: Path) -> dict[str, str]:
    paths = {root / path for path in DISCOVERY}
    for pattern in (".github/workflows/*", "tests/**/conftest.py", "conftest.py"):
        paths.update(root.glob(pattern))
    return {
        path.relative_to(root).as_posix(): sha(path.read_bytes()) for path in sorted(paths) if path.is_file()
    }


def guards(root: Path) -> dict[str, str]:
    """Hash individual declarations so additive tests can preserve the baseline."""
    result = {}
    for path in (root / "tests").rglob("*"):
        if (
            path.is_file() and not path.is_symlink()
            and path.suffix.casefold() in {".json", ".csv", ".txt", ".xml", ".html", ".pdf"}
            and not any(part.startswith(".") for part in path.relative_to(root).parts)
        ):
            with path.open("rb") as stream:
                result[f"{path.relative_to(root).as_posix()}::fixture"] = (
                    hashlib.file_digest(stream, "sha256").hexdigest()
                )
    for path in sorted((root / "tests").rglob("*.py")):
        name = path.relative_to(root).as_posix()
        if not path.name.startswith("test_"):
            result[f"{name}::support"] = sha(ast.dump(ast.parse(path.read_bytes(), filename=name)).encode())
            continue
        tree = ast.parse(path.read_bytes(), filename=name)

        def record(nodes: list[ast.stmt], prefix: str) -> None:
            support = []
            for node in nodes:
                if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                    cls = f"{prefix}::{node.name}"
                    header = [node.bases, [keyword.value for keyword in node.keywords], node.decorator_list]
                    result[f"{cls}::header"] = sha(
                        repr([[ast.dump(item) for item in group] for group in header]).encode()
                    )
                    record(node.body, cls)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                    "test_"
                ):
                    key = f"{prefix}::{node.name}"
                    require(key not in result, f"Duplicate test definition {key}")
                    result[key] = sha(ast.dump(node).encode())
                else:
                    support.append(ast.dump(node))
            result[f"{prefix}::support"] = sha(repr(support).encode())

        record(tree.body, name)
    return result


def source_compare(baseline: dict, root: Path, *, product_only: bool = False) -> list[str]:
    require(baseline.get("schema") == 1, "Unsupported test baseline schema")
    differences = []
    expected_policy = baseline["policy"]
    actual_policy = policy_files(root)
    for path in sorted(expected_policy.keys() | actual_policy.keys()):
        if expected_policy.get(path) != actual_policy.get(path):
            differences.append(f"Discovery or verification policy changed: {path}")
    actual = guards(root)
    for key, fingerprint in baseline["guards"].items():
        if (
            product_only
            and suite(key).startswith("factory-")
            and not (root / "factory" / "__main__.py").is_file()
            and key not in actual
        ):
            continue
        if actual.get(key) != fingerprint:
            differences.append(f"Existing test or support code changed: {key}")
    return differences


def revision(root: Path) -> str:
    return local_git_read(root, "rev-parse", "HEAD").decode("ascii").strip()


def source_fingerprint(root: Path, evidence: dict) -> str:
    content = {**evidence["policy"], **evidence["guards"]}
    # Include tracked inputs even outside Python packages, plus the current
    # bootstrap's nonignored additions in executable/test source directories.
    tracked = local_git_read(root, "ls-files", "-z")
    added = local_git_read(
        root, "ls-files", "-z", "--others", "--exclude-standard", "--",
        "aksharamd", "factory", "benchmarks", "tests", "scripts", ".github",
    )
    untracked_sources = {
        name for name in added.decode("utf-8").split("\0")
        # Bootstrap reports are authored after verification. Committed reports
        # are covered by the tracked input set like every other tracked file.
        if not (name.startswith("factory/") and name.endswith(".md"))
    }
    for name in (set(tracked.decode("utf-8").split("\0")) | untracked_sources) - {"", BASELINE.as_posix()}:
        path = root / name
        if path.is_symlink():
            content[name] = "symlink:" + str(path.readlink())
        elif path.is_file():
            with path.open("rb") as stream:
                content[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            content[name] = "missing"
    return sha(json.dumps(content, sort_keys=True).encode())


def compare(baseline: dict, current: dict, selected: str) -> dict:
    def select(node: str) -> bool:
        return selected == "release" or suite(node) == selected

    require(baseline.get("schema") == current.get("schema") == 1, "Unsupported test evidence schema")
    old = {node for node in baseline["node_ids"] if select(node)}
    new = {node for node in current["node_ids"] if select(node)}
    issues = [f"Missing test: {node}" for node in sorted(old - new)]
    for node in sorted(new):
        before = baseline.get("results", {}).get(node, {}).get("outcome")
        after = current.get("results", {}).get(node, {}).get("outcome")
        if (
            after == "failed"
            or (after in {"skipped", "deselected", "xfailed"} and after != before)
            or (current.get("executed") and after not in OUTCOMES)
        ):
            issues.append(f"Test outcome changed: {node} ({before or 'unrecorded'} to {after})")
    for module, previous in baseline.get("coverage", {}).items():
        current_module = current.get("coverage", {}).get(module)
        if current.get("executed") and (
            not current_module or current_module["percent_covered"] < previous["percent_covered"]
        ):
            issues.append(f"Module coverage decreased or is unavailable: {module}")
    return {
        "suite": selected,
        "baseline_total": len(old),
        "current_total": len(new),
        "added": sorted(new - old),
        "regressions": issues,
    }


class Evidence:
    def __init__(self) -> None:
        self.nodes: list[str] = []
        self.results: dict[str, dict] = {}

    def pytest_collection_finish(self, session) -> None:
        self.nodes = sorted(item.nodeid for item in session.items)

    def pytest_deselected(self, items) -> None:
        for item in items:
            self.results[item.nodeid] = {"outcome": "deselected", "seconds": 0.0}

    def pytest_runtest_logreport(self, report) -> None:
        item = self.results.setdefault(report.nodeid, {"outcome": "", "seconds": 0.0})
        item["seconds"] += report.duration
        if report.failed:
            item["outcome"] = "failed"
        elif item["outcome"] != "failed" and (report.skipped or report.when == "call"):
            if hasattr(report, "wasxfail"):
                item["outcome"] = "xfailed" if report.skipped else "xpassed"
            else:
                item["outcome"] = report.outcome


def valid_performance(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    samples = value.get("samples_ms")
    return (
        value.get("gate") == "layout-100-pages"
        and value.get("threshold_ms") == 50
        and value.get("instrumentation") == "no trace, profiler, or sys.monitoring tools"
        and value.get("warmup_calls") == 1
        and isinstance(samples, list) and len(samples) == 10
        and all(type(sample) in (float, int) and math.isfinite(sample) and 0 <= sample < 50 for sample in samples)
    )


def capture_performance(root: Path) -> dict:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("COV", "PYTEST_"))}
    env["AKSHARA_REQUIRE_UNTRACED_PERFORMANCE"] = "1"
    result = subprocess.run(  # nosec B603 fixed executable and case
        [sys.executable, "-m", "pytest", PERFORMANCE_CASE, "--no-cov", "-q", "-s", "--tb=short"],
        cwd=root, env=env, capture_output=True, timeout=90, check=False, text=True, encoding="utf-8",
    )
    print(result.stdout, end="")
    require(result.returncode == 0, "Untraced performance gate failed")
    records = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"gate":')]
    require(len(records) == 1 and valid_performance(records[0]), "Missing or invalid untraced performance evidence")
    return records[0]


def capture(root: Path, *, execute: bool = False, coverage_file: Path | None = None) -> dict:
    import pytest

    evidence = Evidence()
    require(
        not os.environ.get("PYTEST_ADDOPTS") and not os.environ.get("PYTEST_PLUGINS"),
        "External pytest options or plugins would change test discovery",
    )
    argv = ["tests/", "--tb=short", "-q"]
    if not execute:
        argv.append("--collect-only")
    if coverage_file is not None:
        require(execute, "Coverage requires test execution")
        argv += ["--cov=aksharamd", f"--cov-report=json:{coverage_file}", "--cov-fail-under=72"]
    source = {"revision": revision(root), "policy": policy_files(root), "guards": guards(root)}
    fingerprint = source_fingerprint(root, source)
    previous = Path.cwd()
    os.chdir(root)
    try:
        exit_code = int(pytest.main(argv, plugins=[evidence]))
    finally:
        os.chdir(previous)
    require(execute or exit_code == 0, "Pytest collection failed")
    performance = capture_performance(root) if execute and exit_code == 0 and coverage_file is not None else None
    require(
        source["revision"] == revision(root)
        and source["guards"] == guards(root)
        and source["policy"] == policy_files(root)
        and fingerprint == source_fingerprint(root, source),
        "Test sources or revision changed during evidence capture",
    )
    versions = {}
    for name in ("pytest", "pytest-cov", "coverage", "pytest-mock"):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            continue
    result = {
        "schema": 1,
        **source,
        "source_sha256": fingerprint,
        "executed": execute,
        "exit_code": exit_code,
        "performance": performance,
        "command": ["python", "-m", "pytest", *argv],
        "environment": {
            "python": platform.python_version(),
            "platform": platform.system(),
            "architecture": platform.machine(),
            "packages": versions,
        },
        "node_ids": evidence.nodes,
        "results": evidence.results,
        "coverage": {
            name.replace("\\", "/"): data["summary"]
            for name, data in json.loads(coverage_file.read_text(encoding="utf-8"))["files"].items()
        }
        if coverage_file is not None and coverage_file.is_file()
        else {},
    }
    return result


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def require_operational_baseline(root: Path) -> None:
    baseline = read(root / BASELINE)
    require(
        baseline.get("executed") is True and baseline.get("exit_code") == 0
        and bool(baseline.get("coverage")) and valid_performance(baseline.get("performance")),
        "Promote the independently reviewed executed test baseline before claiming tasks",
    )
    require(not source_compare(baseline, root), "Trusted checkout differs from the approved test baseline")


def report(evidence: dict) -> dict:
    groups = {}
    for name in SUITES:
        nodes = [node for node in evidence["node_ids"] if name == "release" or suite(node) == name]
        counts = Counter(
            result["outcome"]
            for node, result in evidence["results"].items()
            if name == "release" or suite(node) == name
        )
        groups[name] = {"collected": len(nodes), **{status: counts[status] for status in OUTCOMES}}
    return {
        "revision": evidence["revision"],
        "suites": groups,
        "executed": evidence["executed"],
        "coverage_modules": len(evidence["coverage"]),
    }


def cli(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="test_action", required=True)
    inv = actions.add_parser("inventory")
    inv.add_argument("--output", type=Path, required=True)
    inv.add_argument("--run", action="store_true")
    inv.add_argument("--coverage", type=Path)
    baseline = actions.add_parser("baseline")
    baseline.add_argument("--inventory", type=Path, required=True)
    baseline.add_argument("--reason", required=True)
    check = actions.add_parser("compare")
    check.add_argument("--inventory", type=Path, required=True)
    check.add_argument("--suite", choices=SUITES, default="release")
    check.add_argument(
        "--require-run", action="store_true", help="Require a successful run with module coverage."
    )
    summary = actions.add_parser("report")
    summary.add_argument("--inventory", type=Path, default=BASELINE)


def write(path: Path, value: dict) -> None:
    data = json.dumps(value, sort_keys=True, ensure_ascii=True, indent=2) + "\n"
    path.write_text(data, encoding="utf-8", newline="\n")


def same_destination(first: Path, second: Path) -> bool:
    return first.resolve() == second.resolve() or (
        first.exists() and second.exists() and first.samefile(second)
    )


def run_cli(args, root: Path) -> int:
    action = args.test_action
    if action == "inventory":
        require(
            not same_destination(args.output, root / BASELINE),
            "Inventory cannot write the trusted baseline",
        )
        if args.coverage is not None:
            require(
                not same_destination(args.coverage, root / BASELINE)
                and not same_destination(args.coverage, args.output),
                "Coverage output aliases the trusted baseline or inventory",
            )
            require(not args.coverage.exists(), "Coverage evidence requires a new output file")
        require(
            not args.output.resolve().is_relative_to(root)
            and (args.coverage is None or not args.coverage.resolve().is_relative_to(root)),
            "Test evidence outputs must be outside the repository",
        )
        document = capture(root, execute=args.run, coverage_file=args.coverage)
        write(args.output, document)
        print(json.dumps(report(document), indent=2))
        return document["exit_code"]
    document = read(args.inventory)
    if action == "baseline":
        require(
            bool(args.reason.strip()) and document["exit_code"] == 0,
            "Baseline update requires justification and successful evidence",
        )
        require(
            not source_compare(document, root) and document["guards"] == guards(root),
            "Inventory does not describe the current test sources",
        )
        if (root / BASELINE).is_file():
            previous = read(root / BASELINE)
            require(
                document["executed"] and bool(document["coverage"])
                and valid_performance(document.get("performance")),
                "Replacing a baseline requires executed evidence with coverage and performance",
            )
            document["previous_baseline_sha256"] = sha((root / BASELINE).read_bytes())
            document["approved_removals"] = sorted(set(previous["node_ids"]) - set(document["node_ids"]))
        require(
            document["revision"] == revision(root)
            and document["source_sha256"] == source_fingerprint(root, document),
            "Inventory revision or source fingerprint changed",
        )
        document["approval_reason"] = args.reason
        write(root / BASELINE, document)
        return 0
    if action == "report":
        print(json.dumps(report(document), indent=2))
        return 0
    baseline = read(root / BASELINE)
    if args.require_run:
        require(
            document["executed"] and document["exit_code"] == 0 and bool(document["coverage"])
            and valid_performance(document.get("performance")),
            "Release comparison requires successful test execution, module coverage and performance",
        )
        require(
            not source_compare(document, root) and document["guards"] == guards(root),
            "Release evidence does not describe current test sources",
        )
        require(
            document["revision"] == revision(root)
            and document["source_sha256"] == source_fingerprint(root, document),
            "Release inventory revision or source fingerprint changed",
        )
    comparison = compare(baseline, document, args.suite)
    comparison["regressions"].extend(source_compare(baseline, root))
    print(json.dumps(comparison, indent=2))
    return int(bool(comparison["regressions"]))
