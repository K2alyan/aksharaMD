from zipfile import ZipFile

import openpyxl

from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers import spreadsheet


def test_streaming_understated_dimension_preserves_observed_cells(tmp_path, monkeypatch):
    source = tmp_path / "source.xlsx"
    path = tmp_path / "stale.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["ID", "Value", "Unit"])
    wb.active.cell(4, 4, -23.75)
    wb.save(source)
    wb.close()
    with ZipFile(source) as original, ZipFile(path, "w") as target:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert b'dimension ref="A1:D4"' in data
                data = data.replace(b'dimension ref="A1:D4"', b'dimension ref="A1:A1"')
            target.writestr(name, data)
    monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    ctx = spreadsheet.XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(tmp_path)))
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert (table.row_count, table.column_count) == (4, 4)
    assert len(table.cells) == 16
    assert table.cells[-1].raw_value == -23.75
    assert table.metadata["omitted_rows"] is None
    assert table.metadata["omitted_rows_basis"] == "unknown"
