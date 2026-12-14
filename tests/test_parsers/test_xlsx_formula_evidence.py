"""Check the distinction between formula expressions and cached values."""

import json
from zipfile import ZipFile

import openpyxl
import pytest

from aksharamd.compiler import Compiler
from aksharamd.plugins.parsers import spreadsheet


def _source(tmp_path):
    path = tmp_path / "sample.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PRIVATE"
    ws.append(["Alpha", "=6-19"])
    ws.append(["Beta", 0])
    ws.append(["Gamma", False])
    wb.save(path)
    wb.close()
    return path


def _compile(path, tmp_path):
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    assert not ctx.validation.errors
    issues = json.loads((out / "validation.json").read_text(encoding="utf8"))["issues"]
    evidence = [i for i in issues if i["code"].startswith("W_XLSX_FORMULA")]
    for issue in evidence:
        assert issue["code"] in ctx.manifest.warning_codes
        assert issue["message"] in ctx.manifest.warnings
        assert issue["metadata"]["warning_maturity"] == "candidate"
        assert issue["metadata"]["sheet_number"] == 1
        assert "PRIVATE" not in json.dumps(issue)
        assert "6-19" not in json.dumps(issue)
    return ctx, evidence


def test_missing_result_is_not_evaluated(tmp_path):
    ctx, evidence = _compile(_source(tmp_path), tmp_path)
    (warning,) = evidence
    assert warning["code"] == "W_XLSX_FORMULA_NO_VALUE"
    assert warning["metadata"]["formula_count"] == 1
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    cell = table.cells[1]
    assert cell.raw_value is None and cell.text == cell.formula == "=6-19"


@pytest.mark.parametrize("cached", [-13, 0])
def test_compact_sheet_keeps_formula_alongside_cache(tmp_path, cached):
    path = tmp_path / "cached.xlsx"
    with ZipFile(_source(tmp_path)) as source, ZipFile(path, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert b"<f>6-19</f><v></v>" in data
                data = data.replace(b"<v></v>", f"<v>{cached}</v>".encode(), 1)
            target.writestr(name, data)
    ctx, evidence = _compile(path, tmp_path)
    assert not evidence
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    cell = table.cells[1]
    assert (cell.row, cell.column, cell.formula, cell.raw_value) == (0, 1, "=6-19", cached)
    assert cell.text == str(cached)


def test_secondary_workbook_failure_is_disclosed(tmp_path, monkeypatch):
    path = _source(tmp_path)
    load = openpyxl.load_workbook

    def partial(*args, **kwargs):
        if not kwargs.get("data_only"):
            raise ValueError("PRIVATE")
        return load(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", partial)
    _, evidence = _compile(path, tmp_path)
    (warning,) = evidence
    assert warning["code"] == "W_XLSX_FORMULA_UNAVAILABLE"


def test_streaming_does_not_infer_missing_results(tmp_path, monkeypatch):
    monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    _, evidence = _compile(_source(tmp_path), tmp_path)
    assert not evidence
