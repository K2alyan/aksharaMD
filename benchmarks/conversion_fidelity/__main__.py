"""Run the offline PDF conversion demonstration."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

from aksharamd import __version__
from aksharamd.compiler import Compiler

from . import latex_table_case, public_case, usgs_case
from .checks import evaluate
from .fixture import pymupdf, write_plain_text, write_source

DEFAULT_CASE = "regional-operations"
PINNED_CASES = {case.CASE_NAME: case for case in (public_case, usgs_case, latex_table_case)}
ARTIFACTS = {
    "source_pdf": "source.pdf",
    "plain_text_baseline": "baseline.txt",
    "converted_markdown": "converted/document.md",
    "converted_json": "converted/document.json",
    "compiler_manifest": "converted/manifest.json",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(
    output_dir: Path, *, case: str = DEFAULT_CASE, source_path: Path | None = None,
) -> dict:
    if case != DEFAULT_CASE and case not in PINNED_CASES:
        raise ValueError(f"unknown case: {case}")
    pinned_case = PINNED_CASES.get(case)
    if pinned_case is None and source_path is not None:
        raise ValueError("--source applies only to pinned PDF cases")
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise ValueError(f"output directory must be empty: {output_dir}")
    source = output_dir / ARTIFACTS["source_pdf"]
    baseline = output_dir / ARTIFACTS["plain_text_baseline"]
    markdown = output_dir / ARTIFACTS["converted_markdown"]
    document = output_dir / ARTIFACTS["converted_json"]
    provenance = {
        "fixture": f"{case}-v1",
        "compiler_entry_point": "aksharamd.compiler.Compiler.compile",
        "compiler_options": {"safe_mode": True},
        "aksharamd_version": __version__,
        "pymupdf_version": pymupdf.VersionBind,
        "python_version": platform.python_version(),
    }
    if pinned_case is not None:
        provenance.update({
            "source_url": pinned_case.SOURCE_URL,
            "source_license": pinned_case.SOURCE_LICENSE,
            "expected_source_sha256": pinned_case.SOURCE_SHA256,
        })
    failures = []
    checks = []
    stage = "write_source"
    try:
        if pinned_case is not None:
            stage = "bind_source"
            if source_path is None:
                raise ValueError(f"--source must name the local PDF for {case}")
            payload = source_path.read_bytes()
            observed_sha256 = hashlib.sha256(payload).hexdigest()
            provenance["observed_source_sha256"] = observed_sha256
            if observed_sha256 != pinned_case.SOURCE_SHA256:
                raise ValueError("source PDF SHA-256 does not match the declared case")
            source.write_bytes(payload)
        else:
            write_source(source)
        stage = "write_plain_text"
        write_plain_text(source, baseline)
        stage = "compile"
        context = Compiler(output_dir=str(markdown.parent), safe_mode=True).compile(str(source))
        provenance.update({
            "parser_name": context.parser_name,
            "parser_version": context.parser_version,
            "parser_configuration_id": context.parser_configuration_id,
            "capture_id": context.capture_id,
        })
        if context.document is None:
            raise RuntimeError("compiler did not produce a document")
        if context.capture_id != _sha256(source):
            raise RuntimeError("compiler capture ID does not match the emitted source PDF")
        stage = "evaluate_exports"
        checks, failures = evaluate(markdown, document, case=case)
    except Exception as exc:
        failures.append({"stage": stage, "type": type(exc).__name__, "message": str(exc)})

    artifacts = {}
    for name, relative_path in ARTIFACTS.items():
        path = output_dir / relative_path
        artifacts[name] = {"path": relative_path, "sha256": _sha256(path) if path.is_file() else None}
    report = {
        "schema_version": 1,
        "scope": pinned_case.SCOPE if pinned_case is not None else (
            "source-authored synthetic native-text PDF with two captioned tables"
        ),
        "status": "error" if failures else "pass" if all(
            check["status"] == "verified" for check in checks
        ) else "fail",
        "provenance": provenance,
        "artifacts": artifacts,
        "checks": checks,
        "failures": failures,
    }
    (output_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--case", choices=(DEFAULT_CASE, *PINNED_CASES), default=DEFAULT_CASE)
    parser.add_argument("--source", type=Path, help="local PDF for a pinned case")
    args = parser.parse_args()
    try:
        report = run(args.output_dir, case=args.case, source_path=args.source)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{report['status']}: {args.output_dir / 'report.json'}")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
