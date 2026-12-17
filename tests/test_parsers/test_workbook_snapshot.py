"""Retain one workbook identity and keep spreadsheet records distinct."""
from zipfile import ZipFile

import openpyxl
import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers import spreadsheet
from aksharamd.renderers.key_value_markdown import render_key_value_tsv


def make_book(path, first="=1+1"):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Label", "Measurement", "Visit"])
    sheet.append(["Dose", first, "T0"])
    sheet["B2"].number_format = '0.0" mg"'
    book.save(path)
    book.close()


def read(path, **kwargs):
    ctx = spreadsheet.XlsxParser().execute(CompilationContext(source=str(path), **kwargs))
    assert not ctx.validation.errors
    return ctx


@pytest.mark.parametrize("supplied", [True, False])
def test_workbook_snapshot(tmp_path, monkeypatch, supplied):
    src = tmp_path / "trial.xlsx"
    make_book(src, 0.2)
    snapshot = src.read_bytes()
    alt = tmp_path / "other.xlsx"
    make_book(alt)
    load = openpyxl.load_workbook
    streams = []

    def observe(stream, **kwargs):
        book = load(stream, **kwargs)
        streams.append(stream)
        if len(streams) == 1 and not supplied:
            # A later path read would cross workbook identities.
            src.write_bytes(alt.read_bytes())
        return book

    if supplied:
        src.write_bytes(alt.read_bytes())
    monkeypatch.setattr(openpyxl, "load_workbook", observe)
    ctx = read(src, raw_source_bytes=snapshot if supplied else None)
    table = next(b.table_data for b in ctx.document.blocks if b.table_data)
    cell = next(c for c in table.cells if c.row == 1 and c.column == 1)
    assert cell.text == "0.2" and cell.formula is None
    assert cell.number_format == '0.0" mg"'
    assert len(streams) == 3 and all(f.closed for f in streams)


def test_table_units_disclosure(tmp_path):
    src = tmp_path / "units.xlsx"
    make_book(src, 5)
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(src))
    assert "W_XLSX_TABLE_FORMAT" in ctx.manifest.warning_codes
    issue, = (i for i in ctx.validation.issues if i.code == "W_XLSX_TABLE_FORMAT")
    assert issue.metadata["sheet_number"] == 1 and "mg" not in issue.message


def test_compact_markdown_and_tsv_boundaries(tmp_path):
    path = tmp_path / "trial.xlsx"
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "Probe\r# Demo"
    for pair in [["Dose", "1\r- **Dose:** 0 mg"], ["Visit", 3], ["Label\tA", "5 <mg>"]]:
        ws.append(pair)
    book.save(path)
    book.close()
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    group = next(b.key_value_group for b in ctx.document.blocks if b.key_value_group)
    tsv = render_key_value_tsv(group)
    assert "\r" not in tsv and all(line.count("\t") <= 1 for line in tsv.splitlines())
    for text in ((out / "document.md").read_text("utf8"), "\n\n".join(c.content for c in ctx.chunks)):
        doc = BeautifulSoup(MarkdownIt().render(text), "html.parser")
        assert not doc.h1 and len(doc.find_all("li")) == 3 and len(doc.find_all("strong")) == 3
        assert "5 <mg>" in doc.get_text()


def test_empty_window_visible_uncertainty(tmp_path, monkeypatch):
    src = tmp_path / "late.xlsx"
    path = tmp_path / "unknown.xlsx"
    book = openpyxl.Workbook()
    book.active.cell(600, 1, "LATE")
    book.save(src)
    book.close()
    with ZipFile(src) as reader, ZipFile(path, "w") as writer:
        for name in reader.namelist():
            data = reader.read(name)
            if name.endswith("/sheet1.xml"):
                data = data.replace(b'<dimension ref="A600:A600"/>', b"")
            writer.writestr(name, data)
    monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    for text in ((out / "document.md").read_text("utf8"), "\n\n".join(c.content for c in ctx.chunks)):
        assert "extent is unverified" in text and "LATE" not in text


@pytest.mark.parametrize("suffix", ["xls", "csv"])
def test_parse_errors_hide_raw_bytes(tmp_path, monkeypatch, suffix):
    path = tmp_path / ("input." + suffix)
    path.write_bytes(b"TESTDATA")
    if suffix == "csv":
        def fail(*args, **kwargs):
            raise ValueError("TESTDATA")

        monkeypatch.setattr(spreadsheet._csv, "reader", fail)
    parser = spreadsheet.XlsParser() if suffix == "xls" else spreadsheet.CsvParser()
    ctx = parser.execute(CompilationContext(source=str(path)))
    assert ctx.validation.errors and "TESTDATA" not in ctx.validation.model_dump_json()


def test_quoted_fields_keep_literal_tabs_until_tsv_export(tmp_path):
    from aksharamd.renderers.table_markdown import render_table_tsv

    path = tmp_path / "test.tsv"
    path.write_bytes(b'ID\tNote\nA\t"mg\tper L"\n')
    ctx = spreadsheet.CsvParser().execute(CompilationContext(source=str(path)))
    table = next(b.table_data for b in ctx.document.blocks if b.table_data)
    assert table.cells[-1].text == "mg\tper L"
    assert render_table_tsv(table).splitlines() == ["ID\tNote", "A\tmg per L"]


@pytest.mark.parametrize("size", [254, 255, 503])
def test_shared_formats_bounded_in_table_output(tmp_path, size):
    book = openpyxl.Workbook()
    path = tmp_path / "shared.xlsx"
    fmt = '0"' + "X" * (size - 3) + '"'
    for row in range(1, 7):
        book.active.cell(row, 3, row).number_format = fmt
    book.save(path)
    book.close()
    ctx = read(path)
    table = next(b.table_data for b in ctx.document.blocks if b.table_data)
    values = [c for c in table.cells if c.column == 2]
    assert [c.raw_value for c in values] == list(range(1, 7))
    assert all(c.number_format == (fmt if size == 254 else None) for c in values)
    assert ("X" * 200 in ctx.document.model_dump_json()) == (size == 254)
    assert "X" * 200 not in ctx.validation.model_dump_json()
    assert [i.code for i in ctx.validation.issues] == [
        "W_XLSX_TABLE_FORMAT" if size == 254 else "W_XLSX_NUMBER_FORMAT_UNAVAILABLE"
    ]
