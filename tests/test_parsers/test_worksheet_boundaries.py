"""Workbook boundaries must survive parsing, optimization and chunking."""
from zipfile import ZipFile

import openpyxl
import pytest

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.models.block import BlockType
from aksharamd.plugins.optimizers.token import TokenOptimizer
from aksharamd.plugins.parsers import spreadsheet


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("ext", ["xlsx", "xlsm"])
def test_empty_worksheet_boundaries(tmp_path, monkeypatch, streaming, ext):
    if streaming:
        monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    path = tmp_path / f"boundaries.{ext}"
    book = openpyxl.Workbook()
    book.active.title = "Notes"
    book.create_sheet("Unused")
    values = book.create_sheet("Results")
    values.append(["ID", "Dose", "Unit"])
    values.append(["Q15", -17.5, "mg"])
    book.create_sheet("End")
    names = book.sheetnames
    book.save(path)
    book.close()
    md, ctx = Compiler(output_dir=str(tmp_path / "out")).compile_to_string(str(path))
    assert not ctx.validation.errors
    assert [b.content for b in ctx.document.blocks if b.type == BlockType.HEADING] == names
    assert [s for s in md.splitlines() if s.startswith("## ")] == ["## " + n for n in names]
    chunks = [c for c in ctx.chunks if "Q15" in c.content]
    assert len(chunks) == 1
    assert chunks[0].heading == "Results"
    assert chunks[0].metadata["sheet"] == "Results"


@pytest.mark.parametrize("ext", ["xltx", "xltm"])
def test_direct_template_parser_keeps_sheet_names(tmp_path, ext):
    # Template extensions are declared on XlsxParser but have no registry entry.
    path = tmp_path / f"template.{ext}"
    book = openpyxl.Workbook()
    book.template = True
    book.active.title = "Notes"
    book.create_sheet("Results").append([1, 2, 3])
    book.save(path)
    book.close()
    ctx = spreadsheet.XlsxParser().execute(CompilationContext(source=str(path)))
    blocks = TokenOptimizer().execute(ctx).document.blocks
    assert [b.content for b in blocks if b.type == BlockType.HEADING] == ["Notes", "Results"]


@pytest.mark.parametrize("ranges", [
    ("B1:B2", "A2:B2"),
    ("A2:B2", "B1:B2"),
    ("A1:B2", "B2:C3"),
])
def test_overlap_is_content_free_and_fails_closed(tmp_path, ranges, caplog):
    source = tmp_path / "origin.xlsx"
    path = tmp_path / "bad.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["Header", "Row"])
    ws = book.create_sheet("PRIVATE-SHEET")
    ws.append(["Dose", "PRIVATE-VALUE"])
    ws.append(["Max", 5])
    book.save(source)
    book.close()
    tags = "".join(f'<mergeCell ref="{area}"/>' for area in ranges)
    extra = f'<mergeCells count="2">{tags}</mergeCells>'.encode()
    with ZipFile(source) as src, ZipFile(path, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name.endswith("sheet2.xml"):
                data = data.replace(b"</sheetData>", b"</sheetData>" + extra)
            dst.writestr(name, data)
    md, ctx = Compiler(output_dir=str(tmp_path / "out")).compile_to_string(str(path))
    assert "XLSX_PARSE_ERROR" in [i.code for i in ctx.validation.errors]
    assert "PRIVATE" not in ctx.validation.model_dump_json() + caplog.text
    assert ctx.document is None and not ctx.chunks and not md


def test_table_validation_error_is_private_and_closes_workbook(tmp_path, monkeypatch, caplog):
    path = tmp_path / "validation.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["PRIVATE", "Dose", "mg"])
    book.save(path)
    book.close()
    streams = []
    load = openpyxl.load_workbook
    table = spreadsheet.TableData

    def observe(stream, **kwargs):
        streams.append(stream)
        return load(stream, **kwargs)

    def invalid(**kwargs):
        return table(**{**kwargs, "row_count": "PRIVATE"})

    monkeypatch.setattr(openpyxl, "load_workbook", observe)
    monkeypatch.setattr(spreadsheet, "TableData", invalid)
    md, ctx = Compiler(output_dir=str(tmp_path / "out")).compile_to_string(str(path))
    assert [i.code for i in ctx.validation.errors] == ["XLSX_PARSE_ERROR"]
    assert "PRIVATE" not in ctx.validation.model_dump_json() + caplog.text
    assert not md and not ctx.document and not ctx.chunks
    assert streams and all(s.closed for s in streams)
