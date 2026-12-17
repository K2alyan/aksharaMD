"""Exercise formula objects and the single-pass cached-value preview."""

import json
from zipfile import ZipFile

import openpyxl
import pytest
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from aksharamd.compiler import Compiler
from aksharamd.plugins.parsers import spreadsheet


def _workbook(tmp_path, value, cached=None):
    path = tmp_path / "source.xlsx"
    book = openpyxl.Workbook()
    book.active.title = "PRIVATE"
    book.active.append(["Alpha", value])
    book.active.append(["Beta", 0])
    book.active.append(["Gamma", -7])
    book.save(path)
    book.close()
    if cached is None:
        return path

    # openpyxl writes the expression but cannot calculate the cached result.
    target = tmp_path / "cached.xlsx"
    with ZipFile(path) as original, ZipFile(target, "w") as output:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert b"<v></v>" in data
                data = data.replace(b"<v></v>", f"<v>{cached}</v>".encode(), 1)
            output.writestr(name, data)
    return target


def _compile(tmp_path, path):
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    assert not ctx.validation.errors
    issues = json.loads((out / "validation.json").read_text(encoding="utf8"))["issues"]
    evidence = [i for i in issues if i["code"].startswith("W_XLSX_")]
    for issue in evidence:
        assert issue["code"] in ctx.manifest.warning_codes
        assert issue["message"] in ctx.manifest.warnings
        assert issue["metadata"]["warning_maturity"] == "candidate"
        assert all(s not in json.dumps(issue) for s in ("PRIVATE", "B1:B2", "A1:A2", "C9"))
    return ctx, evidence


@pytest.mark.parametrize("cached", [None, 0, -17])
def test_array_keeps_expression_only_at_anchor(tmp_path, cached):
    source = _workbook(tmp_path, ArrayFormula("B1:B2", "=A1:A2"), cached)
    ctx, evidence = _compile(tmp_path, source)
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    anchor = table.cells[1]
    assert anchor.metadata == {"formula_kind": "array", "formula_range": "B1:B2"}
    assert (anchor.row, anchor.column, anchor.formula) == (0, 1, "=A1:A2")
    assert anchor.raw_value == cached
    assert anchor.text == ("=A1:A2" if cached is None else str(cached))
    assert table.cells[3].raw_value == 0 and table.cells[3].formula is None
    assert [i["code"] for i in evidence] == (["W_XLSX_FORMULA_NO_VALUE"] if cached is None else [])


@pytest.mark.parametrize("cached", [None, 0])
def test_data_table_has_definition_without_expression(tmp_path, cached):
    source = _workbook(tmp_path, DataTableFormula("B1:B2", r1="C9"), cached)
    ctx, evidence = _compile(tmp_path, source)
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    anchor = table.cells[1]
    assert anchor.metadata == {"formula_kind": "dataTable", "formula_range": "B1:B2"}
    assert anchor.data_type == "f" and anchor.formula is None
    assert anchor.raw_value == cached
    assert anchor.text == ("" if cached is None else str(cached))
    (issue,) = evidence
    assert issue["code"] == "W_XLSX_FORMULA_DATA_TABLE"
    assert issue["metadata"]["data_table_count"] == 1


def test_empty_array_expression_is_not_an_equals_sign(tmp_path):
    source = _workbook(tmp_path, ArrayFormula("B1:B2"))
    ctx, evidence = _compile(tmp_path, source)
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert table.cells[1].formula is None and table.cells[1].text == ""
    assert [i["code"] for i in evidence] == ["W_XLSX_FORMULA_UNAVAILABLE"]


@pytest.mark.parametrize("value", ["=A1:A2", 0])
def test_streaming_discloses_mode_without_inferring_formula_presence(tmp_path, monkeypatch, value):
    path = _workbook(tmp_path, value)
    monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    calls = []
    load = openpyxl.load_workbook

    def observe(*args, **kwargs):
        calls.append((kwargs["read_only"], kwargs["data_only"]))
        return load(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", observe)
    _, evidence = _compile(tmp_path, path)
    assert calls == [(True, True)]
    (issue,) = evidence
    assert issue["code"] == "W_XLSX_STREAMING_LIMIT"
    assert "formula_count" not in issue["metadata"]
