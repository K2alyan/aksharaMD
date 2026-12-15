"""Ownership and bounded fallback for HTML extraction."""

import pytest
from markdown_it import MarkdownIt

from aksharamd.context import CompilationContext
from aksharamd.plugins.chunkers.semantic import SemanticChunker
from aksharamd.plugins.parsers.html import HTMLParser


def parse(tmp_path, html):
    path = tmp_path / "sample.html"
    path.write_text(html, encoding="utf8")
    ctx = HTMLParser().execute(CompilationContext(source=str(path), output_dir=str(tmp_path)))
    assert not ctx.validation.errors
    return ctx


def codes(ctx):
    return {i.code for i in ctx.validation.issues}


def test_shared_and_empty_definitions_are_distinct_in_chunks(tmp_path):
    outputs = []
    for middle in ["<dd></dd>", ""]:
        ctx = parse(tmp_path, f"<dl><dt>Dose</dt>{middle}<dt>Max</dt><dd>-12 mg</dd></dl>")
        chunks = SemanticChunker(max_tokens=2).execute(ctx).chunks
        outputs.append([c.content for c in chunks])
        assert any("Max" in c.content and "-12 mg" in c.content for c in chunks)
        assert "W_HTML_DEFINITION_GROUP" in codes(ctx)
    assert outputs[0] != outputs[1]
    assert "[empty]" in outputs[0][0] and "Dose" in outputs[1][0]


def test_div_pairs_and_multiple_definitions(tmp_path):
    ctx = parse(tmp_path, "<dl><div><dt>pH</dt><dd>7</dd></div></dl>")
    assert ctx.document.blocks[0].key_value_group.entries[0].value == "7"
    assert not codes(ctx)
    ctx = parse(tmp_path, "<dl><dt>A</dt><dd>1</dd><dd>2</dd></dl>")
    assert ctx.document.blocks[0].content.count("Definition -") == 2


def test_markup_does_not_reach_definitions(tmp_path):
    ctx = parse(tmp_path, "<dl><dt>A</dt><dt>B</dt><dd>X<?x SECRET?><!DOCTYPE PRIVATE>Y</dd></dl>")
    text = " ".join(b.content for b in ctx.document.blocks)
    assert "SECRET" not in text and "PRIVATE" not in text
    assert "X" in text and "Y" in text


@pytest.mark.parametrize("html", [
    "<table><div><tr><td>Keep</td></tr></div></table>",
    "<table><tr><td>One</td></tr><div><tr><td>Keep</td></tr></div></table>",
    "<table><tr><td>One<tr><td>Keep</table>",
    "<ul><li>Top<div><ul>Keep<li>Tail</li></ul></div></li></ul>",
])
def test_unmodelled_content_survives(tmp_path, html):
    ctx = parse(tmp_path, html)
    assert " ".join(b.content for b in ctx.document.blocks).count("Keep") == 1
    assert codes(ctx)


@pytest.mark.parametrize("cols,rows", [(21, 1), (10, 300)])
def test_grid_area_and_width_are_bounded(tmp_path, cols, rows):
    row = '<td rowspan="50" colspan="50">Data</td>' * cols
    ctx = parse(tmp_path, "<table><tr>" + row + "</tr>" + "<tr></tr>" * (rows - 1) + "</table>")
    block, = ctx.document.blocks
    assert not block.table_data and block.content.count("Data") == cols
    assert codes(ctx) == {"W_HTML_TABLE_SPAN"}


def test_empty_fallback_has_no_phantom_block(tmp_path):
    ctx = parse(tmp_path, '<table><tr><td colspan="51"></td></tr></table><p>End</p>')
    assert [b.content for b in ctx.document.blocks] == ["End"]


def test_list_rendering_disclosure_and_control(tmp_path):
    ctx = parse(tmp_path, '<ol start="12"><li>Start<ul><li>-2</li></ul>Then stop</li></ol>')
    text = ctx.document.blocks[0].content
    assert "12. Start" in text and text.index("-2") < text.index("Then stop")
    assert "W_HTML_LIST_RENDERING" in codes(ctx)
    rendered = MarkdownIt().render(text)
    assert rendered.count("Then stop") == 1
    assert rendered.index("</ul>") < rendered.index("Then stop") < rendered.index("</ol>")
    assert "W_HTML_LIST_RENDERING" in codes(parse(tmp_path, "<ol reversed><li>A</li></ol>"))
    assert not codes(parse(tmp_path, "<ul><li>Plain</li></ul>"))


def test_ordinal_conversion_and_grid_boundaries(tmp_path):
    ctx = parse(tmp_path, '<ol start="' + "9" * 4000 + '"><li>First</li></ol>')
    assert ctx.document.blocks[0].content == "1. First"
    row = '<td colspan="50">A</td>' * 20 + '<td colspan="24">B</td>'
    ctx = parse(tmp_path, "<table><tr>" + row + "</tr></table>")
    assert ctx.document.blocks[0].table_data.column_count == 1024
    assert not codes(ctx)


def test_multi_value_and_missing_term_are_distinguishable(tmp_path):
    a = parse(tmp_path, "<dl><dt>A</dt><dd>1</dd><dd>2</dd></dl>")
    b = parse(tmp_path, "<dl><dt>A</dt><dd>1</dd><dt>2</dt></dl>")
    assert [x.content for x in a.document.blocks] != [x.content for x in b.document.blocks]
    assert b.document.blocks[-1].content == "Term - 2"
