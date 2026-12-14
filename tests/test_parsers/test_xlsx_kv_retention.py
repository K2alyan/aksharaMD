"""Do not discard unpaired values when recognizing key-value worksheets."""

import openpyxl
import pytest

from aksharamd.context import CompilationContext
from aksharamd.models.block import BlockType
from aksharamd.plugins.parsers.spreadsheet import XlsxParser


@pytest.mark.parametrize("value", [0, False, "-17 mg", "=6-19", None])
def test_unlabelled_value_survives(tmp_path, value):
    book = openpyxl.Workbook()
    sheet = book.active
    for k in ("Alpha", "Beta", "Gamma"):
        sheet.append([k, 2])
    sheet.cell(5, 2, value)
    path = tmp_path / "probe.xlsx"
    book.save(path)
    book.close()
    ctx = XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(tmp_path)))
    if value is None:
        assert any(b.type == BlockType.KEY_VALUE_GROUP for b in ctx.document.blocks)
        return
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    cell = next(c for c in table.cells if (c.row, c.column) == (4, 1))
    assert cell.text == str(value)
    if value == "=6-19":
        assert cell.formula == value and cell.raw_value is None
