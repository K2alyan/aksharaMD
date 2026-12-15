"""Bounded XLSX previews must not invent labels or exact omission counts."""
from zipfile import ZipFile

import openpyxl
import pytest

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.plugins.chunkers.semantic import SemanticChunker
from aksharamd.plugins.parsers import spreadsheet as xlsx


def read(path):
    return xlsx.XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(path.parent)))


@pytest.mark.parametrize("hint", [501, 700])
def test_streaming_omission_evidence(tmp_path, monkeypatch, hint):
    src = tmp_path / "src.xlsx"
    path = tmp_path / "sample.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["ID", "Unit", "Value"])
    book.active.cell(502, 3, "PRIVATE")
    book.active.cell(2000, 3, "END")
    book.save(src)
    book.close()
    with ZipFile(src) as z, ZipFile(path, "w") as dest:
        for name in z.namelist():
            data = z.read(name)
            if name.endswith("/sheet1.xml"):
                data = data.replace(b"A1:C2000", f"A1:C{hint}".encode())
            dest.writestr(name, data)
    monkeypatch.setattr(xlsx, "_XLSX_LARGE_FILE_BYTES", 0)
    ctx = read(path)
    table, = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert table.row_count == 501
    assert "PRIVATE" not in ctx.document.model_dump_json() + ctx.validation.model_dump_json()
    assert "W_XLSX_PREVIEW_LIMIT" in [i.code for i in ctx.validation.issues]
    if hint == 501:
        assert "W_XLSX_DIMENSION_UNCERTAIN" in [i.code for i in ctx.validation.issues]
        assert table.metadata["omitted_rows"] is None
    else:
        assert table.metadata["omitted_rows_basis"] == "declared"
    assert "199 additional rows omitted" not in ctx.document.model_dump_json()


@pytest.mark.parametrize("streaming", [False, True])
def test_formula_label_is_not_a_repeated_header(tmp_path, monkeypatch, streaming):
    path = tmp_path / "labels.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["Alpha", "=6-19"])
    for i in range(1, 18):
        book.active.append([f"Measure{i}", -i])
    book.save(path)
    book.close()
    if streaming:
        monkeypatch.setattr(xlsx, "_XLSX_LARGE_FILE_BYTES", 0)
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    chunks = SemanticChunker(max_tokens=48).execute(ctx).chunks
    markdown = (tmp_path / "out" / "document.md").read_text(encoding="utf8")
    assert markdown.count("Alpha") == 1
    assert sum(c.content.count("Alpha") for c in chunks) == 1
    if streaming:
        assert "=6-19" not in markdown
        assert "W_XLSX_STREAMING_LIMIT" in ctx.manifest.warning_codes
    else:
        table, = [b.table_data for b in ctx.document.blocks if b.table_data]
        assert table.header_rows == [] and table.header_detection == "none"
        assert all(c.metadata["header_rows"] == [] for c in chunks if c.metadata.get("table_id"))
        assert "=6-19" in markdown and "Alpha | =6-19 |\n| ---" not in markdown


def test_long_formula_text_only_is_clipped(tmp_path):
    path = tmp_path / "expression.xlsx"
    value = "=" + "1+" * 60 + "2"
    book = openpyxl.Workbook()
    book.active.append(["Alpha", value])
    book.save(path)
    book.close()
    ctx = read(path)
    cell = next(b.table_data for b in ctx.document.blocks if b.table_data).cells[1]
    assert cell.text == value[:80] + "…" and cell.formula == value
    assert [i.code for i in ctx.validation.issues].count("W_XLSX_CELL_LIMIT") == 1


def test_close_all_handles_on_failed_table(tmp_path, monkeypatch):
    path = tmp_path / "failure.xlsx"
    book = openpyxl.Workbook()
    book.active.cell(3, 3, 7).number_format = '0.00'
    book.save(path)
    book.close()
    load = openpyxl.load_workbook
    opened, closed = [], []

    def track(*args, **kwargs):
        wb = load(*args, **kwargs)
        opened.append(wb)
        close = wb.close

        def record():
            closed.append(wb)
            close()

        wb.close = record
        return wb

    def fail(**kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(openpyxl, "load_workbook", track)
    monkeypatch.setattr(xlsx, "TableData", fail)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        read(path)
    assert len(opened) == 3 and closed == opened[::-1]


def test_bad_number_format_is_not_formula_error(tmp_path, monkeypatch):
    path = tmp_path / "format.xlsx"
    book = openpyxl.Workbook()
    book.active.cell(3, 3, 5)
    book.save(path)
    book.close()

    def fail(cell):
        raise ValueError("PRIVATE")

    monkeypatch.setattr(openpyxl.cell.cell.Cell, "number_format", property(fail), raising=False)
    ctx = read(path)
    assert [i.code for i in ctx.validation.issues] == ["W_XLSX_NUMBER_FORMAT_UNAVAILABLE"]
    assert "PRIVATE" not in ctx.validation.model_dump_json()


def test_source_coordinate_and_compact_format_isolation(tmp_path):
    path = tmp_path / "offset.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.cell(4, 3, 0).number_format = "0.00%"
    sheet.cell(5, 4, 2).number_format = "0.000"
    compact = book.create_sheet("Compact")
    for i, key in enumerate(["Alpha", "Beta", "Gamma"], 1):
        compact.cell(i, 1, key)
        compact.cell(i, 2, i).number_format = '0"PRIVATE"'
    book.save(path)
    book.close()
    ctx = read(path)
    table, = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert [(c.row, c.column, c.number_format) for c in table.cells if c.number_format] == [
        (3, 2, "0.00%"), (4, 3, "0.000"),
    ]
    group, = [b.key_value_group for b in ctx.document.blocks if b.key_value_group]
    assert "PRIVATE" not in group.model_dump_json()
    assert [e.value for e in group.entries] == ["1", "2", "3"]


def test_streaming_threshold_equality(tmp_path, monkeypatch):
    path = tmp_path / "threshold.xlsx"
    book = openpyxl.Workbook()
    book.active.cell(1, 1, "=1+1")
    book.save(path)
    book.close()
    assert xlsx._XLSX_LARGE_FILE_BYTES == 10 * 1024 * 1024
    monkeypatch.setattr(xlsx, "_XLSX_LARGE_FILE_BYTES", path.stat().st_size)
    assert not any(i.code == "W_XLSX_STREAMING_LIMIT" for i in read(path).validation.issues)
    monkeypatch.setattr(xlsx, "_XLSX_LARGE_FILE_BYTES", path.stat().st_size - 1)
    assert any(i.code == "W_XLSX_STREAMING_LIMIT" for i in read(path).validation.issues)
