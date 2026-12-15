"""Worksheet formats on formula-bearing tables must belong to their source cells."""

from xml.etree import ElementTree
from zipfile import ZipFile

import openpyxl
import pytest

from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers.spreadsheet import XlsxParser


def _sheet(tmp_path, width, cached, invalid):
    book = openpyxl.Workbook()
    sheet = book.active
    for i, key in enumerate(["First", "Second", "Third"], 1):
        sheet.cell(i, 1, key)
        sheet.cell(i, 2, "=1+0" if i == 1 else i).number_format = "0.0%"
        if width == 3:
            sheet.cell(i, 3, "Visible")
    book.create_sheet("Other").cell(1, 1, "Heading").number_format = '0"UNRELATED"'
    source = tmp_path / "source.xlsx"
    book.save(source)
    book.close()
    path = tmp_path / "table.xlsx"
    with ZipFile(source) as original, ZipFile(path, "w") as output:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                root = ElementTree.fromstring(data)
                if cached:
                    root.find(".//{*}c[@r='B1']/{*}v").text = "1"
                if invalid:
                    root.find(".//{*}c[@r='B2']").set("s", "-1")
                data = ElementTree.tostring(root)
            output.writestr(name, data)
    return path


def _read(path):
    ctx = XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(path.parent)))
    assert not ctx.validation.errors
    table = next(b.table_data for b in ctx.document.blocks if b.table_data)
    assert "UNRELATED" not in table.model_dump_json()
    assert "UNRELATED" not in ctx.validation.model_dump_json()
    return [c for c in table.cells if c.column == 1], [
        i.metadata["sheet_number"] for i in ctx.validation.issues if i.code == "W_XLSX_NUMBER_FORMAT_UNAVAILABLE"
    ]


@pytest.mark.parametrize("width", [2, 3])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("invalid", [False, True])
def test_table_format_requires_matching_source_reference(tmp_path, width, cached, invalid):
    cells, warnings = _read(_sheet(tmp_path, width, cached, invalid))
    assert cells[0].formula == "=1+0"
    assert [c.text for c in cells] == ["1" if cached else "=1+0", "2", "3"]
    assert [c.number_format for c in cells] == ["0.0%", None if invalid else "0.0%", "0.0%"]
    assert warnings == ([1] if invalid else [])


def test_unavailable_format_check_preserves_formula_and_values(tmp_path, monkeypatch):
    path = _sheet(tmp_path, 2, True, False)
    load = openpyxl.load_workbook

    def unavailable(*args, **kwargs):
        if kwargs.get("read_only"):
            raise ValueError("UNRELATED")
        return load(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", unavailable)
    cells, warnings = _read(path)
    assert [c.text for c in cells] == ["1", "2", "3"]
    assert cells[0].formula == "=1+0"
    assert all(c.number_format is None for c in cells)
    # Both worksheets have formatted cells and neither could be checked.
    assert warnings == [1, 2]
