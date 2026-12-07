"""Exercise the offline demo and intentionally damaged candidate artifacts."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks.conversion_fidelity import latex_table_case, usgs_case
from benchmarks.conversion_fidelity.__main__ import main, run
from benchmarks.conversion_fidelity.checks import evaluate
from benchmarks.conversion_fidelity.public_case import ANCHORS, CASE_NAME, SOURCE_SHA256


@pytest.fixture(scope="module")
def delivery(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("conversion-fidelity")
    result = subprocess.run(
        [sys.executable, "-m", "benchmarks.conversion_fidelity", "--output-dir", str(output)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr + (output / "report.json").read_text()
    return output


def test_offline_delivery_binds_and_checks_the_exported_bytes(delivery: Path) -> None:
    report = json.loads((delivery / "report.json").read_text())
    assert report["status"] == "pass"
    assert not report["failures"]
    assert {check["dimension"] for check in report["checks"]} == {"format", "text", "meaningful_data"}
    assert {check["artifact"] for check in report["checks"]} == {
        "converted/document.md",
        "converted/document.json",
    }
    assert all(check["status"] == "verified" and check["source"] for check in report["checks"])
    assert report["provenance"]["capture_id"] == report["artifacts"]["source_pdf"]["sha256"]
    for artifact in report["artifacts"].values():
        assert hashlib.sha256((delivery / artifact["path"]).read_bytes()).hexdigest() == artifact["sha256"]


@pytest.mark.parametrize(("old", "new", "failed_check"), [
    (
        "The review period ends on 31 December 2025.",
        "",
        "text-and-reading-order",
    ),
    (
        "The figures cover completed operations only. Open claims are excluded from this report.",
        "Open claims are excluded from this report. The figures cover completed operations only.",
        "text-and-reading-order",
    ),
    ("## Reporting Scope", "Reporting Scope", "heading:Reporting Scope"),
    ("| Metric | 2024 | 2025 | Unit |", "| Metric | 2025 | 2024 | Unit |", "captioned-grid:Table 1. North Region"),
    ("| Operating margin | 2.4 | -3.6 | % |", "| Operating margin | 2.4 | 3.6 | % |", "captioned-grid:Table 2. South Region"),
    ("| Operating margin | 8.2 | 9.1 | % |", "| Operating margin | 8.2 | 9.1 | % | extra |", "table-width:Table 1. North Region"),
    ("| Net adjustment | -120 | 32 | USD |", "| Net adjustment | -120 | 32 | EUR |", "captioned-grid:Table 1. North Region"),
    (
        "\n\nTable 2. South Region\n\n| Metric | 2024 | 2025 | Unit |\n| --- | --- | --- | --- |\n",
        "\n",
        "separate-tables",
    ),
])
def test_damaged_markdown_fails_the_relevant_check(
    delivery: Path, tmp_path: Path, old: str, new: str, failed_check: str,
) -> None:
    markdown = (delivery / "converted/document.md").read_text(encoding="utf-8")
    assert old in markdown
    candidate = tmp_path / "document.md"
    candidate.write_text(markdown.replace(old, new, 1), encoding="utf-8")
    checks, failures = evaluate(candidate, delivery / "converted/document.json")
    assert not failures
    assert (failed_check, "converted/document.md") in {
        (check["id"], check["artifact"]) for check in checks if check["status"] == "mismatch"
    }


def test_json_year_cells_require_header_roles(delivery: Path, tmp_path: Path) -> None:
    document = json.loads((delivery / "converted/document.json").read_text())
    table = next(block["table_data"] for block in document["blocks"] if block["type"] == "table")
    table["header_rows"] = []
    candidate = tmp_path / "document.json"
    candidate.write_text(json.dumps(document))
    checks, failures = evaluate(delivery / "converted/document.md", candidate)
    assert not failures
    assert {check["artifact"] for check in checks} == {
        "converted/document.md",
        "converted/document.json",
    }
    assert any(
        check["artifact"] == "converted/document.json"
        and check["id"] == "table-header:Table 1. North Region"
        and check["status"] == "mismatch"
        for check in checks
    )


def test_invalid_json_grid_retains_markdown_checks(delivery: Path, tmp_path: Path) -> None:
    document = json.loads((delivery / "converted/document.json").read_text())
    table = next(block["table_data"] for block in document["blocks"] if block["type"] == "table")
    table["cells"].append(table["cells"][0].copy())
    candidate = tmp_path / "document.json"
    candidate.write_text(json.dumps(document))
    checks, failures = evaluate(delivery / "converted/document.md", candidate)
    assert checks and all(check["status"] == "verified" for check in checks)
    assert [failure["artifact"] for failure in failures] == ["converted/document.json"]


def test_compiler_failure_writes_a_report_and_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    def fail(*args, **kwargs):
        raise RuntimeError("conversion unavailable")

    output = tmp_path / "demo"
    monkeypatch.setattr("aksharamd.compiler.Compiler.compile", fail)
    monkeypatch.setattr(sys, "argv", ["conversion_fidelity", "--output-dir", str(output)])
    assert main() == 1
    report = json.loads((output / "report.json").read_text())
    assert report["status"] == "error"
    assert report["failures"] == [{"stage": "compile", "type": "RuntimeError", "message": "conversion unavailable"}]
    assert report["artifacts"]["source_pdf"]["sha256"]
    assert report["artifacts"]["converted_markdown"]["sha256"] is None


@pytest.mark.parametrize(("case", "sha256"), [
    (CASE_NAME, SOURCE_SHA256),
    (usgs_case.CASE_NAME, usgs_case.SOURCE_SHA256),
    (latex_table_case.CASE_NAME, latex_table_case.SOURCE_SHA256),
])
def test_public_case_rejects_unpinned_pdf_before_compile(
    delivery: Path, tmp_path: Path, case: str, sha256: str,
) -> None:
    wrong_source = delivery / "source.pdf"
    output = tmp_path / "public-case"
    report = run(output, case=case, source_path=wrong_source)
    assert report["status"] == "error"
    assert report["checks"] == []
    assert report["failures"][0]["stage"] == "bind_source"
    assert report["provenance"]["expected_source_sha256"] == sha256
    assert report["provenance"]["observed_source_sha256"] == hashlib.sha256(wrong_source.read_bytes()).hexdigest()
    assert not (output / "source.pdf").exists()
    assert not (output / "converted").exists()


def test_public_case_validates_only_declared_anchors_and_order(tmp_path: Path) -> None:
    markdown = tmp_path / "document.md"
    document = tmp_path / "document.json"
    lines = ["# " + anchor.text if anchor.heading else anchor.text for anchor in ANCHORS]
    # Represent the typographic ligature used in the visually verified source.
    lines[3] = lines[3].replace("filled", "ﬁlled")
    blocks = [
        {"type": "heading" if anchor.heading else "paragraph", "content": anchor.text, "page": anchor.page}
        for anchor in ANCHORS
    ]
    markdown.write_text("\n\n".join(lines), encoding="utf-8")
    document.write_text(json.dumps({"blocks": blocks}), encoding="utf-8")
    checks, failures = evaluate(markdown, document, case=CASE_NAME)
    assert not failures
    assert len(checks) == 30
    assert all(check["status"] == "verified" for check in checks)

    lines[0] = ANCHORS[0].text
    lines[4], lines[5] = lines[5], lines[4]
    blocks[-1]["page"] = 1
    markdown.write_text("\n\n".join(lines), encoding="utf-8")
    document.write_text(json.dumps({"blocks": blocks}), encoding="utf-8")
    checks, failures = evaluate(markdown, document, case=CASE_NAME)
    assert not failures
    assert {(check["artifact"], check["id"]) for check in checks if check["status"] == "mismatch"} == {
        ("converted/document.md", "heading:title"),
        ("converted/document.md", "anchor-reading-order"),
        ("converted/document.json", "anchor-page:second-page-tail"),
    }


def test_latex_table_case_checks_units_and_cell_associations_independently(tmp_path: Path) -> None:
    spec = latex_table_case
    markdown = tmp_path / "document.md"
    document = tmp_path / "document.json"
    grid = (spec.HEADERS, *spec.ROWS)
    formatted = [spec.CAPTION, "", "| " + " | ".join(spec.HEADERS) + " |", "| --- | --- | --- | --- | --- |"]
    formatted.extend("| " + " | ".join(row) + " |" for row in spec.ROWS)
    markdown_text = "\n".join(formatted)
    markdown.write_text(markdown_text, encoding="utf-8")
    table = {
        "row_count": len(grid),
        "column_count": len(spec.HEADERS),
        "header_rows": [0],
        "cells": [
            {"text": value, "row": row_index, "column": col_index}
            for row_index, row in enumerate(grid)
            for col_index, value in enumerate(row)
        ],
    }
    blocks = [
        {"type": "caption", "content": spec.CAPTION, "page": 3},
        {"type": "table", "content": "", "table_data": table, "page": 3},
    ]
    document.write_text(json.dumps({"blocks": blocks}), encoding="utf-8")
    checks, failures = evaluate(markdown, document, case=spec.CASE_NAME)
    assert not failures
    assert len(checks) == 8
    assert all(check["status"] == "verified" for check in checks)

    blocks[0]["page"] = 2
    document.write_text(json.dumps({"blocks": blocks}), encoding="utf-8")
    checks, failures = evaluate(markdown, document, case=spec.CASE_NAME)
    assert not failures
    assert [(check["artifact"], check["id"]) for check in checks if check["status"] == "mismatch"] == [
        ("converted/document.json", "latex-table-caption"),
    ]
    blocks[0]["page"] = 3

    markdown.write_text(markdown_text.replace("Area (km²)", "Area (km)"), encoding="utf-8")
    language = next(cell for cell in table["cells"] if (cell["row"], cell["column"]) == (2, 4))
    capital = next(cell for cell in table["cells"] if (cell["row"], cell["column"]) == (2, 3))
    language["text"], capital["text"] = capital["text"], language["text"]
    document.write_text(json.dumps({"blocks": blocks}), encoding="utf-8")
    checks, failures = evaluate(markdown, document, case=spec.CASE_NAME)
    assert not failures
    assert {(check["artifact"], check["id"]) for check in checks if check["status"] == "mismatch"} == {
        ("converted/document.md", "latex-table-header"),
        ("converted/document.json", "latex-table-values"),
    }


@pytest.fixture()
def notice_blocks() -> list[dict]:
    return [
        {"type": kind, "content": text, "page": 1 if index < 4 else 2}
        for index, (kind, text) in enumerate((
            ("paragraph", "[GX25GH00COM0000]"),
            ("heading", usgs_case.TITLE),
            ("paragraph", "AGENCY: U.S. Geological Survey, Interior. ACTION: Notice of public meeting."),
            ("paragraph", "SUMMARY: The USGS is publishing this notice " + usgs_case.SUMMARY_SPAN),
            ("paragraph", "DATES: Tuesday, July 29, 2025, from 12:00 p.m. to 3:00 p.m. and on "
                          "Wednesday, July 30, 2025, from 12:00 p.m. to 3:00 p.m. Eastern Daylight Time."),
            ("paragraph", "ADDRESSES: Please contact the person listed in the **FOR FURTHER INFORMATION CONTACT** "
                          "section to register for the meeting no later than July 24, 2025."),
            ("paragraph", "FOR FURTHER INFORMATION CONTACT: U.S. Geological Survey; by email at *gmayberry@usgs.gov*; "
                          "or by telephone at (703) 648–6711."),
            ("paragraph", "SUPPLEMENTARY INFORMATION: The meetings are open to the public."),
            ("heading", "Agenda Topics:"),
            ("list", "\n".join("- " + topic for topic in usgs_case.TOPICS)),
            ("paragraph", "Meeting Accessibility/Special Accommodations: Make requests in advance."),
            ("paragraph", "Public Disclosure of Comments: Your comment may be made publicly available."),
            ("paragraph", "Gari Mayberry, USGS, Program Coordinator, Volcano Hazards, Natural Hazards Mission Area."),
            ("paragraph", "[FR Doc. 2025–12869 Filed 7–9–25; 8:45 am]"),
            ("heading", "Notice of Intended Repatriation: Ball State University, Muncie, IN"),
            ("paragraph", "DATES: Repatriation of the cultural items in this notice may occur on or after August 11, 2025."),
            ("paragraph", "ADDRESSES: Send additional requests to the National Park Service."),
        ))
    ]


def _evaluate_notice(blocks: list[dict], directory: Path) -> list[dict]:
    markdown = directory / "document.md"
    document = directory / "document.json"
    markdown.write_text("\n\n".join(
        ("# " if block["type"] == "heading" else "") + block["content"] for block in blocks
    ), encoding="utf-8")
    document.write_text(json.dumps({"blocks": blocks}), encoding="utf-8")
    checks, failures = evaluate(markdown, document, case=usgs_case.CASE_NAME)
    assert not failures
    assert len(checks) == 18
    return checks


def test_usgs_checks_validated_against_source_anchored_controls(notice_blocks: list[dict], tmp_path: Path) -> None:
    checks = _evaluate_notice(notice_blocks, tmp_path)
    assert all(check["status"] == "verified" for check in checks)
    assert {check["id"] for check in checks} == {f"FR-{index}" for index in range(1, 10)}
    assert [check["cohort"] for check in checks].count("original-six") == 12
    assert [check["cohort"] for check in checks].count("summary-span") == 2
    assert [check["cohort"] for check in checks].count("contact-email") == 2
    assert [check["cohort"] for check in checks].count("contact-phone") == 2


@pytest.mark.parametrize(("index", "change", "fr", "status"), [
    (1, {"type": "paragraph"}, "FR-1", "mismatch"),
    (3, {"content": "Unlabeled summary."}, "FR-2", "mismatch"),
    (7, {"content": "SUPPLEMENTARY INFORMATION: The meetings are not open to the public."}, "FR-3", "mismatch"),
    (9, {"type": "paragraph", "content": " — ".join(usgs_case.TOPICS)}, "FR-4", "mismatch"),
    (4, {"content": "DATES: July 29, 2025, from noon to 3 p.m. and July 30, 2025, "
                    "from noon to 5 p.m. Eastern Daylight Time."}, "FR-5", "mismatch"),
    (5, {"content": "ADDRESSES: Please register for the meeting no later than August 11, 2025."}, "FR-6", "mismatch"),
    (3, {"content": "SUMMARY: The USGS is publishing this notice "
                    + usgs_case.SUMMARY_SPAN.replace("Advisory Committee", "Advisory at least Committee", 1)}, "FR-7", "mismatch"),
    (3, {"content": "SUMMARY: The USGS is publishing this notice "
                    + usgs_case.SUMMARY_SPAN.replace("will meet", "will not meet")}, "FR-7", "mismatch"),
    (3, {"content": "SUMMARY: See meeting information. SUMMARY: The USGS is publishing this notice "
                    + usgs_case.SUMMARY_SPAN}, "FR-7", "unassessed"),
    (6, {"content": "FOR FURTHER INFORMATION CONTACT: USGS; by email at *gmayberry@ usgs.gov;*"}, "FR-8", "mismatch"),
    (6, {"content": "FOR FURTHER INFORMATION CONTACT: USGS; by email at gmayberry@usgs.gov.invalid."}, "FR-8", "mismatch"),
    (6, {"content": "FOR FURTHER INFORMATION CONTACT: USGS; by telephone at (703) 648– 6711."}, "FR-9", "mismatch"),
    (6, {"content": "FOR FURTHER INFORMATION CONTACT: USGS; by telephone at (703) 648–67110."}, "FR-9", "mismatch"),
    (0, {"content": "[GX25GH00COM0000] [GX25GH00COM0000]"}, "FR-1", "unassessed"),
])
def test_usgs_rejects_corrupted_or_ambiguous_notice(
    notice_blocks: list[dict], tmp_path: Path, index: int, change: dict, fr: str, status: str,
) -> None:
    notice_blocks[index].update(change)
    checks = _evaluate_notice(notice_blocks, tmp_path)
    assert [check["status"] for check in checks if check["id"] == fr] == [status, status]


def test_usgs_typed_json_roles_require_the_actual_source_pages(notice_blocks: list[dict], tmp_path: Path) -> None:
    notice_blocks[1]["page"] = 2
    notice_blocks[9]["page"] = 1
    checks = _evaluate_notice(notice_blocks, tmp_path)
    assert {(check["artifact"], check["id"]) for check in checks if check["status"] == "mismatch"} == {
        ("converted/document.json", "FR-1"),
        ("converted/document.json", "FR-4"),
    }


def test_usgs_summary_oracle_cannot_borrow_span_from_agency(notice_blocks: list[dict], tmp_path: Path) -> None:
    notice_blocks[2]["content"] += " " + usgs_case.SUMMARY_SPAN
    notice_blocks[3]["content"] = "SUMMARY: The USGS announces a public meeting."
    checks = _evaluate_notice(notice_blocks, tmp_path)
    assert [check["status"] for check in checks if check["id"] == "FR-7"] == ["mismatch", "mismatch"]


def test_usgs_registration_deadline_stays_in_addresses(notice_blocks: list[dict], tmp_path: Path) -> None:
    notice_blocks[5]["content"] = "ADDRESSES: The meetings will be held virtually."
    notice_blocks[6]["content"] += " Please register for the meeting no later than July 24, 2025."
    checks = _evaluate_notice(notice_blocks, tmp_path)
    assert [check["status"] for check in checks if check["id"] == "FR-6"] == ["mismatch", "mismatch"]


def test_usgs_contact_values_cannot_come_from_other_sections(notice_blocks: list[dict], tmp_path: Path) -> None:
    notice_blocks[6]["content"] = (
        "FOR FURTHER INFORMATION CONTACT: USGS; by email at gmayberry@ usgs.gov; by telephone at (703) 648– 6711."
    )
    notice_blocks[3]["content"] += " Learn more by email at gmayberry@usgs.gov or by telephone at (703) 648–6711."
    notice_blocks[-1]["content"] += " Contact us by email at gmayberry@usgs.gov or by telephone at (703) 648–6711."
    checks = _evaluate_notice(notice_blocks, tmp_path)
    assert [check["status"] for check in checks if check["id"] == "FR-8"] == ["mismatch", "mismatch"]
    assert [check["status"] for check in checks if check["id"] == "FR-9"] == ["mismatch", "mismatch"]
