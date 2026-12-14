"""A source merge may extend beyond the bounded table preview."""

import openpyxl
import pytest

from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers.spreadsheet import XlsxParser


@pytest.mark.parametrize(
    "region,row,col,rows,cols",
    [
        ("B2:C3", 1, 1, 2, 2),
        ("T2:V2", 1, 19, 1, 3),
        ("B500:B502", 499, 1, 3, 1),
        ("S501:V502", 500, 18, 2, 4),
    ],
)
def test_preview_intersection(tmp_path, region, row, col, rows, cols):
    path = tmp_path / "span.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Key", "Value", "Unit"])
    sheet.cell(row + 1, col + 1, "PRIVATE")
    sheet.merge_cells(region)
    book.save(path)
    book.close()
    ctx = XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(tmp_path)))
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert table.row_count <= 501 and table.column_count <= 20
    (anchor,) = [c for c in table.cells if c.text == "PRIVATE"]
    assert (anchor.row, anchor.column) == (row, col)
    assert (anchor.row_span, anchor.column_span) == (min(rows, 501 - row), min(cols, 20 - col))
    if region == "B2:C3":
        assert anchor.metadata == {}
    else:
        assert anchor.metadata["source_row_span"] == rows
        assert anchor.metadata["source_column_span"] == cols
        (warning,) = [i for i in ctx.validation.issues if i.code == "W_XLSX_PREVIEW_LIMIT"]
        assert warning.metadata["clipped_merge_count"] == 1
