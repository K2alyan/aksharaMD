"""Compiler-level checks on literal sources, including Markdown with raw HTML enabled."""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from aksharamd.compiler import Compiler
from aksharamd.utils import escape_tag_openers, literal_line

_READER = MarkdownIt("commonmark", {"html": True}).enable("table")
_LABEL = "می\u200cخواهم ශ්‍රී 👩\u200d🔬 \u00ad8.5 mg"


def _compile(path: Path):
    out = path.parent / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(path))
    assert not ctx.validation.errors and ctx.document
    doc = (out / "document.md").read_text("utf8")
    return ctx, doc, [chunk.content for chunk in ctx.chunks]


@pytest.mark.parametrize("markup", [
    "<p>{}</p>",
    "<ul><li>{}</li></ul>",
    "<h1>{}</h1><p>Next observation</p>",
    "<table><tr><td>{}</td></tr></table>",
    "<table><caption>{}</caption><tr><td>5</td></tr></table>",
    "<dl><dt>Dose</dt><dd>{}</dd></dl>",
    '<img alt="{}" src="unused.png">',
])
def test_joiners_and_soft_hyphen_html(tmp_path, markup):
    path = tmp_path / "literal.html"
    path.write_text(markup.format(_LABEL), encoding="utf8")
    ctx, doc, chunks = _compile(path)
    assert _LABEL in ctx.document.model_dump_json()
    assert _LABEL in doc
    assert any(_LABEL in chunk for chunk in chunks)


@pytest.mark.parametrize("columns", [2, 3])
def test_joiners_and_soft_hyphen_workbook(tmp_path, columns):
    import openpyxl

    path = tmp_path / "literal.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "می\u200cخواهم"
    sheet.append(["Dose", _LABEL, "mg"][:columns])
    sheet.append(["Batch", "Test", "X"][:columns])
    book.save(path)
    book.close()
    ctx, doc, chunks = _compile(path)
    assert _LABEL in ctx.document.model_dump_json()
    assert sheet.title in doc and _LABEL in doc
    assert any(_LABEL in chunk for chunk in chunks)


@pytest.mark.parametrize("markup", [
    "<p>{}</p>", "<ul><li>{}</li></ul>", "<ul>stray<li>{}</li></ul>",
    "<blockquote>{}</blockquote>",
    "<table><caption>{}</caption><tr><td>5 mg</td></tr></table>",
    "<div>" * 102 + "<p>{}</p>" + "</div>" * 102,
])
@pytest.mark.parametrize("text", ["<details open", "<StYle", "<pre class='x'", "</div"])
def test_incomplete_block_starts_are_literal(tmp_path, markup, text):
    path = tmp_path / "fragment.html"
    path.write_text(markup.format(text.replace("<", "&lt;")) + "<p>Tail 5 mg</p>", encoding="utf8")
    _, doc, chunks = _compile(path)
    for views in ([doc], chunks):
        rendered = []
        for view in views:
            assert not any(t.type == "html_block" for t in _READER.parse(view))
            rendered.append(BeautifulSoup(_READER.render(view), "html.parser").get_text())
        assert text in "".join(rendered)
        assert "Tail 5 mg" in "".join(rendered)


def test_scalar_controls():
    assert literal_line("\u200b\u00a0<style") == r"\<style"
    for text in ("=A1<B1", "<5", "-1.23", "p<0.05"):
        assert literal_line(text) == text
    for tag in ("<script", "<textarea", "<details open", "<st\u200byle", "<STYLE", "<mg>"):
        escaped = escape_tag_openers(tag)
        assert escaped == escape_tag_openers(escaped)
        assert not any(t.type == "html_block" for t in _READER.parse(escaped))
