"""Synthetic cross-checks for bounded spreadsheet previews."""

import json
from zipfile import ZipFile

import openpyxl
import pytest

from aksharamd.compiler import Compiler
from aksharamd.plugins.parsers import spreadsheet


def _warnings(path, tmp_path, code):
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    assert not ctx.validation.errors
    issues = json.loads((out / "validation.json").read_text(encoding="utf8"))["issues"]
    matches = [issue for issue in issues if issue["code"] == code]
    assert ctx.manifest.warning_codes.count(code) == len(matches)
    assert "PRIVATE" not in json.dumps(matches)
    for issue in matches:
        assert issue["message"] in ctx.manifest.warnings
        assert issue["metadata"]["warning_maturity"] == "candidate"
    return matches


@pytest.mark.parametrize("extension,separator", [("csv", ","), ("tsv", "\t")])
@pytest.mark.parametrize("extra", [0, 2])
def test_delimited_counts_nonblank_records(tmp_path, extension, separator, extra):
    path = tmp_path / f"rows.{extension}"
    path.write_text(("a" + separator + "b\n") * 501 + "\n  \n" + '"PRIVATE\nline"\n' * extra)
    issues = _warnings(path, tmp_path, "W_CSV_ROW_LIMIT")
    assert len(issues) == int(extra > 0)
    if extra:
        assert issues[0]["metadata"]["omitted_row_count"] == extra
        assert issues[0]["metadata"]["row_limit"] == 501


@pytest.mark.parametrize("streaming", [True, False])
@pytest.mark.parametrize("size", [80, 81])
def test_excel_display_clipping(tmp_path, monkeypatch, streaming, size):
    path = tmp_path / "sample.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "PRIVATE"
    for key in ("Alpha", "Beta", "Gamma"):
        wb.active.append([key, "PRIVATE".ljust(size, "x")])
    wb.save(path)
    wb.close()
    if streaming:
        monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    issues = _warnings(path, tmp_path, "W_XLSX_CELL_LIMIT")
    assert len(issues) == int(size > 80)
    if issues:
        assert issues[0]["metadata"]["clipped_cell_count"] == 3
        assert issues[0]["metadata"]["sheet_number"] == 1


@pytest.mark.parametrize("dimension", ["A1:C4", "A1:C1", "A1:A4", None])
def test_streaming_dimensions(tmp_path, monkeypatch, dimension):
    source = tmp_path / "original.xlsx"
    path = tmp_path / "sample.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "PRIVATE"
    wb.active.cell(4, 3, 0)
    wb.save(source)
    wb.close()
    with ZipFile(source) as original, ZipFile(path, "w") as target:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                old = b'<dimension ref="C4:C4"/>'
                assert old in data
                data = data.replace(old, f'<dimension ref="{dimension}"/>'.encode() if dimension else b"")
            target.writestr(name, data)
    monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    issues = _warnings(path, tmp_path, "W_XLSX_DIMENSION_UNCERTAIN")
    assert len(issues) == int(dimension != "A1:C4")
    if issues:
        assert issues[0]["metadata"]["reason"] == ("missing" if dimension is None else "understated")
