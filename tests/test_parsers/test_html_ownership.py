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


@pytest.mark.parametrize("separator", ["<br>", "<hr>", "<a></a>", "<div></div>", "<script>secret</script>"])
def test_separators_do_not_take_definition_ownership(tmp_path, separator):
    ctx = parse(tmp_path, f"<dl><dt>Dose</dt><dd>5 mg</dd>{separator}<dd>max 12 mg</dd></dl>")
    chunk, = SemanticChunker(max_tokens=2).execute(ctx).chunks
    assert chunk.content.strip() == "Term - Dose\nDefinition - 5 mg\nDefinition - max 12 mg"


def test_group_boundaries_and_literal_values(tmp_path):
    ctx = parse(tmp_path, "<dl><div><dt>A</dt>note<dd>1\nTerm - Fake</dd><dd>[empty]</dd></div>"
                "<div><dt>B</dt><dd></dd></div>tail</dl>")
    first, second, tail = ctx.document.blocks
    assert first.content == "Term - A\nContent - note\nDefinition - 1 Term - Fake\nDefinition - Literal - [empty]"
    assert second.content == "Term - B\nDefinition - [empty]"
    assert tail.content == "Content - tail"


def test_list_in_definition_does_not_capture_next_role(tmp_path):
    ctx = parse(tmp_path, "<dl><dt>A</dt><dd><ul><li>x</li><li>y</li></ul></dd><dd>z</dd></dl>")
    text = ctx.document.blocks[0].content
    assert text == "Term - A\nDefinition - - x - y\nDefinition - z"
    assert "<li>" not in MarkdownIt().render(text)


def test_skips_apply_before_ownership_checks(tmp_path):
    from aksharamd.plugins.parsers.html import _SKIP_TAGS

    noise = "".join(f"<{t}>SECRET</{t}>" for t in sorted(_SKIP_TAGS - {"menuitem"})) + '<div class="sidebar">SECRET</div>'
    # BeautifulSoup treats menuitem as void. Its following text is a sibling.
    noise += '<menuitem label="SECRET">'
    ctx = parse(tmp_path, f"<dl><dt>A</dt>{noise}<dd>{noise}B</dd></dl>"
                f"<ul>{noise}<li>C</li></ul><table><tr><td>D</td></tr><template><tr></tr></template></table>")
    pair, item, grid = ctx.document.blocks
    assert pair.key_value_group.entries[0].value == "B" and item.content == "- C"
    assert grid.table_data.row_count == 1 and "SECRET" not in ctx.document.model_dump_json()
    assert not codes(ctx)


@pytest.mark.parametrize("n", [24, 96])
def test_no_ancestor_searches_or_repeated_list_scans(tmp_path, monkeypatch, n):
    from bs4 import Tag

    calls = []
    for method in ("find_parent", "get_text"):
        original = getattr(Tag, method)

        def track(self, *args, _fn=original, **kwargs):
            calls.append(_fn.__name__)
            return _fn(self, *args, **kwargs)

        monkeypatch.setattr(Tag, method, track)
    markup = ("<table><tr><td>" + "<div>" * n + "<table>" + "<tr><td>K</td></tr>" * n
              + "</table>" + "</div>" * n + "</td></tr></table>"
              + "<ul><li>Tail</li>" + "<ul><div>" * n + "</div></ul>" * n + "</ul>")
    grid, item = parse(tmp_path, markup).document.blocks
    assert grid.table_data.row_count == 1 and grid.content.count("K") == n
    assert item.content == "- Tail"
    assert "find_parent" not in calls and len(calls) <= 3


@pytest.mark.parametrize("tag", ["ul", 'ol start="17"'])
def test_nested_list_without_return(tmp_path, tag):
    markup = f'<ol start="12"><li>A<{tag}><li>B</li></{tag[:2]}></li></ol>'
    text = parse(tmp_path, markup).document.blocks[0].content
    rendered = MarkdownIt().render(text)
    assert rendered.index("<li>B") < rendered.index("</li>")


@pytest.mark.parametrize("attrs,text", [
    ('start="-1"', "value"), ('start="999999999"', "first</li><li>next"), ('type="i"', "x"),
    ("", "-"), ("", "+"), ("", "# heading"), ("", "> quote"), ("", "1) new"), ("", "---"),
])
def test_marker_ambiguity_warned(tmp_path, attrs, text):
    assert "W_HTML_LIST_RENDERING" in codes(parse(tmp_path, f"<ol {attrs}><li>{text}</li></ol>"))


def test_stray_list_boundaries(tmp_path):
    ctx = parse(tmp_path, "<ul><li>Dose</li><li>-12 mg</li>note<li>End</li></ul>")
    assert ctx.document.blocks[0].content.splitlines() == ["Dose", "-12 mg", "note", "End"]
    assert codes(ctx) == {"W_HTML_LIST_TEXT"}


def test_skip_inside_div_and_shared_value(tmp_path):
    ctx = parse(tmp_path, "<dl><div><dt>Dose</dt><dd>x<script>SECRET</script>y</dd>"
                "<script>SECRET</script><dd>z<style>SECRET</style></dd></div></dl>")
    block, = ctx.document.blocks
    assert block.content == "Term - Dose\nDefinition - x y\nDefinition - z"


def test_ordered_depth_limit_and_long_ordinal_bound(tmp_path):
    from aksharamd.plugins.parsers.html import _MAX_DEPTH

    for start, width in [("12", 4), ("9" * 18, 2)]:
        markup = (f'<ol start="{start}"><li>before' * _MAX_DEPTH
                  + "<ul><li>limit</li></ul>" + "after</li></ol>" * _MAX_DEPTH)
        ctx = parse(tmp_path, markup)
        lines = ctx.document.blocks[0].content.splitlines()
        assert " " * (width * _MAX_DEPTH) + "limit" in lines
        assert "W_HTML_LIST_DEPTH" in codes(ctx)
        assert max(len(line) - len(line.lstrip()) for line in lines) <= 400


def test_separate_list_preflight_cost(tmp_path, monkeypatch):
    from bs4 import Tag

    calls = []
    original = Tag.get_text

    def track(self, *args, **kwargs):
        calls.append(self.name)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Tag, "get_text", track)
    ctx = parse(tmp_path, "<ul><li>only</li>" + "<ul><div>" * 96 + "</div></ul>" * 96 + "</ul>")
    assert ctx.document.blocks[0].content == "- only"
    assert calls == []
