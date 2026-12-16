"""End-to-end review challenges on synthetic input only."""
from zipfile import ZipFile

import openpyxl
import pytest
from markdown_it import MarkdownIt
from openpyxl.chart import BarChart, Reference

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.plugins.chunkers.semantic import SemanticChunker
from aksharamd.plugins.parsers import html, spreadsheet


def compile_html(tmp_path, source):
    path = tmp_path / "data.html"
    path.write_text(source, encoding="utf8")
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    assert not ctx.validation.errors
    text = (out / "document.md").read_text("utf8")
    chunks = SemanticChunker(max_tokens=3).execute(ctx).chunks
    return ctx, text, "\n".join(c.content for c in chunks), MarkdownIt("commonmark").enable("table").render(text)


@pytest.mark.parametrize("markup,code", [
    ("<table><tr><td>A</td><div><td>Dose</td></div></tr></table>", "W_HTML_TABLE_SPAN"),
    ("<table><tr><th>Drug<th>Dose</tr><tr><td>A<td>-12 mg</tr></table>", "W_HTML_TABLE_SPAN"),
    ("<ol><li>first<li>Dose</ol>", "W_HTML_LIST_TEXT"),
    ("<dl><dt>Dose<dd>5 mg<dt>Max<dd>-12 mg</dl>", "W_HTML_DEFINITION_GROUP"),
    ("<div>" * 102 + "<dl><dt>Dose</dt><dd>5 mg</dd></dl>" + "</div>" * 102, "W_HTML_DEPTH"),
])
def test_recovered_markup(tmp_path, markup, code):
    ctx, text, chunks, rendered = compile_html(tmp_path, markup)
    assert text.count("Dose") == chunks.count("Dose") == rendered.count("Dose") == 1
    assert code in ctx.manifest.warning_codes
    assert all(not b.table_data for b in ctx.document.blocks)
    assert "Term - Dose 5 mg Max" not in text


@pytest.mark.parametrize("wrapper", [
    "<dl><dt>Dose</dt><dd>{}</dd></dl>",
    "<dl><dt>Dose</dt><dt>Alias</dt><dd>{}</dd></dl>",
    "<ul><li>{}</li></ul>",
    "<table><tr><td>{}</td></tr></table>",
])
@pytest.mark.parametrize("value,expected", [
    ("-1<b>2</b>.4 mg", "-12.4 mg"), ("1.2<span>3</span> mg", "1.23 mg"),
    ("10<sup>-3</sup> mg/m<sup>2</sup>", "10^(-3) mg/m^(2)"),
    ("1<br>2 mg", "1 2 mg"), ("1 <b>2</b> mg", "1 2 mg"),
    ("1\n- 3 mg", "1 - 3 mg"),
])
def test_numeric_inline_boundaries(tmp_path, wrapper, value, expected):
    _, text, chunks, rendered = compile_html(tmp_path, wrapper.format(value))
    assert all(expected in view for view in (text, chunks, rendered))


def test_definition_no_asset_reads(tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail("definition fallback read an image")

    monkeypatch.setattr(html, "_extract_image_bytes", forbidden)
    ctx, text, chunks, _ = compile_html(tmp_path, '<dl><dt>A</dt><dd>v<img src="PRIVATE" alt="chart">'
                                        '</dd><dd><img src="PRIVATE"></dd></dl>')
    assert not ctx.document.assets and "chart" in text and "chart" in chunks
    assert "PRIVATE" not in ctx.document.model_dump_json() + chunks
    assert "W_HTML_DEFINITION_GROUP" in ctx.manifest.warning_codes


def xlsx(path, streaming, monkeypatch):
    if streaming:
        monkeypatch.setattr(spreadsheet, "_XLSX_LARGE_FILE_BYTES", 0)
    return spreadsheet.XlsxParser().execute(CompilationContext(source=str(path), output_dir=str(path.parent)))


@pytest.mark.parametrize("streaming", [False, True])
def test_chart_sheet_and_merged_value(tmp_path, streaming, monkeypatch):
    path = tmp_path / "chart.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    for row in [("Dose", 2), ("Beta", None), ("Gamma", 5)]:
        sheet.append(row)
    sheet.merge_cells("B1:B2")
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=3))
    book.create_chartsheet("PRIVATE").add_chart(chart)
    book.create_sheet("Next").append([0, 1, 2])
    book.save(path)
    book.close()
    ctx = xlsx(path, streaming, monkeypatch)
    assert not ctx.validation.errors
    assert "W_XLSX_CHART_SHEET" in {i.code for i in ctx.validation.issues}
    assert "PRIVATE" not in ctx.validation.model_dump_json()
    tables = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert tables[-1].sheet == "Next"
    if not streaming:
        assert tables[0].cells[1].row_span == 2
        assert tables[0].header_rows == []


@pytest.mark.parametrize("streaming", [False, True])
def test_malformed_number_is_private_and_handles_close(tmp_path, streaming, monkeypatch):
    path = tmp_path / "bad.xlsx"
    src = tmp_path / "src.xlsx"
    book = openpyxl.Workbook()
    book.active.cell(1, 1, -4)
    book.save(src)
    book.close()
    with ZipFile(src) as z, ZipFile(path, "w") as dest:
        for name in z.namelist():
            data = z.read(name)
            if name.endswith("sheet1.xml"):
                assert b"<v>-4</v>" in data
                data = data.replace(b"<v>-4</v>", b"<v>PRIVATE</v>")
            dest.writestr(name, data)
    ctx = xlsx(path, streaming, monkeypatch)
    assert ctx.validation.errors
    assert "PRIVATE" not in ctx.validation.model_dump_json()
    assert ctx.document is None
    path.rename(tmp_path / "closed.xlsx")


@pytest.mark.parametrize("sign", ["-", "+"])
def test_rendered_sign_and_unit(tmp_path, sign):
    ctx, _, chunks, rendered = compile_html(
        tmp_path, f"<ul><li>{sign} 3 mg</li></ul><dl><dt>Dose</dt><dd>5 &lt;mg&gt;</dd></dl>",
    )
    assert f"{sign} 3 mg" in rendered and "5 &lt;mg&gt;" in rendered
    assert f"{sign} 3 mg" in chunks
    assert "W_HTML_LIST_RENDERING" in ctx.manifest.warning_codes


def test_compact_display_format_warning(tmp_path, monkeypatch):
    path = tmp_path / "format.xlsx"
    book = openpyxl.Workbook()
    for key, value in [("Dose", -3), ("Max", 0.2), ("Min", 0)]:
        book.active.append([key, value])
    book.active["B1"].number_format = '0" mg"'
    book.active["B2"].number_format = "0.0%"
    book.save(path)
    book.close()
    ctx = xlsx(path, False, monkeypatch)
    assert "W_XLSX_COMPACT_FORMAT" in {i.code for i in ctx.validation.issues}
    group, = [b.key_value_group for b in ctx.document.blocks if b.key_value_group]
    assert [e.value for e in group.entries] == ["-3", "0.2", "0"]


@pytest.mark.parametrize("markup,expected", [
    ("<ol><li>Dose -1<b>2</b> mg<li>Max 4 mg</ol>", "Dose -12 mg"),
    ("<ul>note<li>10<sup>-3</sup> mg</li></ul>", "10^(-3) mg"),
    ("<ul><li>header</li>\n- 3 mg</ul>", "- 3 mg"),
    ("<table><tr><td>-1<!--hidden-->2 mg</td></tr></table>", "-12 mg"),
    ("<dl><dt>Dose</dt><dd>1<code>2</code>.3 mg</dd></dl>", "12.3 mg"),
])
def test_recovery_preserves_signs_and_digits(tmp_path, markup, expected):
    _, _, chunks, rendered = compile_html(tmp_path, markup)
    assert expected in rendered and expected in chunks


def test_units_in_caption_and_literal_markup(tmp_path):
    ctx, text, chunks, rendered = compile_html(
        tmp_path, "<table><caption>Dose in mg</caption><tr><th>Trial</th></tr><tr><td>5 &lt;mg&gt;</td></tr></table>"
        "<dl><dt>A</dt><dt>B</dt><dd>5 &lt;mg&gt;</dd></dl><ul><li>5 &lt;mg&gt;</li></ul>",
    )
    table = next(b.table_data for b in ctx.document.blocks if b.table_data)
    assert table.caption == "Dose in mg"
    assert text.count("Dose in mg") == chunks.count("Dose in mg") == rendered.count("Dose in mg") == 1
    assert rendered.count("5 &lt;mg&gt;") == 3


def test_repeated_header_work_limit(tmp_path, monkeypatch):
    from aksharamd.plugins.chunkers import table_splitter

    monkeypatch.setattr(table_splitter, "_MAX_REPEATED_HEADER_CHARS", 100)
    ctx, _, _, _ = compile_html(tmp_path, "<table><tr><th>Large header</th></tr>"
                                + "<tr><td>5 mg</td></tr>" * 12 + "</table>")
    chunk, = SemanticChunker(max_tokens=3).execute(ctx).chunks
    assert chunk.content.count("5 mg") == 12 and chunk.content.count("Large header") == 1
    assert chunk.metadata["over_budget"] and "oversize_row" not in chunk.metadata


@pytest.mark.parametrize("inner", [
    "<ul><li>5 &lt;unit&gt;</li></ul>",
    "<table><tr><td>5 &lt;unit&gt;</td></tr></table>",
    r"5 \&lt;unit&gt;",
])
def test_nested_unit_escaping_is_idempotent(tmp_path, inner):
    _, text, chunks, rendered = compile_html(tmp_path, f"<dl><dt>A</dt><dt>B</dt><dd>{inner}</dd></dl>")
    assert "&lt;unit&gt;" in rendered and "<unit>" not in rendered
    assert all("&lt;unit>" in view or r"\<unit>" in view for view in (text, chunks))


def test_tag_escape_composition_and_comparison_control():
    from aksharamd.utils import escape_tag_openers

    assert escape_tag_openers("=A1<B1") == "=A1<B1"
    for count in range(10):
        sample = "\\" * count + "<unit>"
        once = escape_tag_openers(sample)
        assert once == escape_tag_openers(once)
        assert "&lt;unit&gt;" in MarkdownIt().render(once)
