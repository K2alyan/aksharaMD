"""Distinguish reported sheet extent from the number of omitted non-empty values."""

import json
from pathlib import Path

import openpyxl
import pytest

from aksharamd.compiler import Compiler
from aksharamd.plugins.parsers import spreadsheet


@pytest.mark.parametrize("width", [20, 21])
@pytest.mark.parametrize("streaming", [False, True])
def test_sheet_extent(tmp_path, monkeypatch, width, streaming):
    path = tmp_path / "source.xlsx"
    wb = openpyxl.Workbook()
    for index in range(2):
        sheet = wb.active if not index else wb.create_sheet()
        sheet.title = f"PRIVATE_{index}"
        sheet.append(["ID", "Value", "Unit"])
        sheet.cell(2, width, "PRIVATE_VAL")
    wb.save(path)
    wb.close()
    if streaming:
        monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    issues = json.loads((Path(ctx.output_dir) / "validation.json").read_text(encoding="utf8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_XLSX_PREVIEW_LIMIT"]
    assert len(warnings) == ctx.manifest.warning_codes.count("W_XLSX_PREVIEW_LIMIT")
    tables = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert len(tables) == 2
    assert all(t.column_count == 20 for t in tables)
    if width == 20:
        assert not warnings
        assert tables[0].cells[-1].text == "PRIVATE_VAL"
        return
    assert len(warnings) == 2
    assert "PRIVATE" not in json.dumps(warnings)
    for n, w in enumerate(warnings, 1):
        assert w["metadata"] == dict(
            parser="xlsx_parser",
            sheet_number=n,
            column_limit=20,
            worksheet_columns=21,
            warning_maturity="candidate",
        )
        assert w["message"] in ctx.manifest.warnings


def test_sparse_key_value_sheet_row_limit(tmp_path):
    path = tmp_path / "sparse.xlsx"
    wb = openpyxl.Workbook()
    sheet = wb.active
    for k in ("Alpha", "Beta", "Gamma"):
        sheet.append([k, 4])
    sheet.cell(502, 2, "PRIVATE")
    wb.save(path)
    wb.close()
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    (warning,) = [i for i in ctx.validation.issues if i.code == "W_XLSX_PREVIEW_LIMIT"]
    assert warning.metadata == dict(
        parser="xlsx_parser", sheet_number=1, row_limit=501, worksheet_rows=502, warning_maturity="candidate"
    )
