"""Synthetic worksheet dimensions must survive bounded iteration."""

import openpyxl
import pytest

from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers import spreadsheet


@pytest.mark.parametrize("last", [2, 4, 500, 501, 502])
@pytest.mark.parametrize("streaming", [False, True])
def test_preview_keeps_interior_blanks_without_phantom_rows(tmp_path, monkeypatch, last, streaming):
    path = tmp_path / "sample.xlsx"
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.append(["ID", "Value", "Unit"])
    sheet.cell(last, 2, -12.75)
    wb.save(path)
    wb.close()
    if streaming:
        monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    ctx = spreadsheet.XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(tmp_path)))
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert (table.row_count, table.column_count) == (min(501, last), 3)
    assert len(table.cells) == 3 * min(last, 501)
    assert table.metadata["omitted_rows"] == max(0, last - 501)
    assert table.metadata["read_only_mode"] is streaming
    if last <= 501:
        assert table.cells[-2].raw_value == -12.75
        assert table.cells[-2].row == last - 1
    if last > 2:
        assert table.cells[4].text == ""
