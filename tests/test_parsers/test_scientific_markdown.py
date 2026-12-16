"""Rendered facts must survive extraction, recovery and retrieval."""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from aksharamd.compiler import Compiler
from aksharamd.plugins.chunkers.semantic import SemanticChunker
from aksharamd.plugins.exporters.multimodal import build_multimodal_content
from aksharamd.plugins.parsers import html

_READER = MarkdownIt("commonmark").enable("table")


def views(root: Path, markup: str):
    src = root / "sample.html"
    src.write_text(f"<html><body>{markup}</body></html>", encoding="utf8")
    out = root / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(src))
    assert not ctx.validation.errors
    chunks = SemanticChunker(max_tokens=4).execute(ctx).chunks
    texts = [(out / "document.md").read_text("utf8"), "\n\n".join(c.content for c in chunks)]
    return ctx, [BeautifulSoup(_READER.render(t), "html.parser") for t in texts]


@pytest.mark.parametrize("markup,code", [
    ("<table><tr><td>Drug<td>{}</tr></table>", "W_HTML_TABLE_SPAN"),
    ("<dl><dt>Dose<dd>{}<dt>Max<dd>12 mg</dl>", "W_HTML_DEFINITION_GROUP"),
    ("<div>" * 102 + "<p>{}</p>" + "</div>" * 102, "W_HTML_DEPTH"),
    ("<p>{}</p>", None), ("<h2>{}</h2>", None),
    ("<ul><li>{}</li></ul>", None), ("<ul>control<li>{}</li></ul>", "W_HTML_LIST_TEXT"),
    ("<table><caption>{}</caption><tr><td>Value</td></tr></table>", None),
    ("<blockquote>{}</blockquote>", None),
    ("<dl><dt>Dose</dt><dd>{}</dd></dl>", None),
])
@pytest.mark.parametrize("unit", ["&lt;mg&gt;", "&lt;m&#8203;g&gt;"])
def test_literal_units_across_recovery(tmp_path, markup, code, unit):
    ctx, outputs = views(tmp_path, markup.format("&gt;=5 " + unit))
    if code:
        assert code in ctx.manifest.warning_codes
    for doc in outputs:
        assert ">=5 <mg>" in doc.get_text()
        assert doc.find("mg") is None


@pytest.mark.parametrize("value", [
    "> 5 mg/L", ">5", ">=5", "# Threshold", "- 4 mg", "+ 5 mg", "---", "===",
    "1. Repeat dose", "1) Repeat dose", "* Item", "~~~", "###", "___", "***",
    "\x60\x60\x60code", "-12 mg", "<5", "1.2e-6 mol/L",
])
@pytest.mark.parametrize("stray", ["", "Thresholds"])
def test_list_content_is_literal(tmp_path, value, stray):
    ctx, outputs = views(tmp_path, f"<ul>{stray}<li>{value}</li><li>End</li></ul>")
    if not stray and value == "-12 mg":
        assert not ctx.manifest.warning_codes
    for doc in outputs:
        assert value in doc.get_text() and "End" in doc.get_text()
        assert len(doc.find_all("li")) == (0 if stray else 2)
        assert not doc.find(["blockquote", "pre", "hr", "h1", "h2", "h3", "ol"])


@pytest.mark.parametrize("tag", ["font", "tt", "big", "bdi", "bdo", "q", "samp", "data", "dfn", "u"])
def test_inline_annotation_does_not_split_precision(tmp_path, tag):
    _, outputs = views(tmp_path, f"<p>1<{tag}>2</{tag}>.5 mg</p>")
    for doc in outputs:
        assert "12.5 mg" in doc.get_text()


@pytest.mark.parametrize("tag", ["s", "strike", "del"])
def test_invalidated_dose_cannot_form_a_new_number(tmp_path, tag):
    _, outputs = views(tmp_path, f"<table><tr><td><{tag}>5</{tag}><ins>50</ins> mg</td></tr></table>")
    for doc in outputs:
        text = doc.get_text()
        assert "550" not in text and "5" in text and "50" in text
        assert "deleted" in text.lower() and "inserted" in text.lower()


def test_struck_and_underlined_digits(tmp_path):
    _, outputs = views(tmp_path, "<p><s>5</s><u>10</u> mg</p>")
    for doc in outputs:
        assert "510" not in doc.get_text() and "10 mg" in doc.get_text()


def test_table_outside_text_is_not_dropped(tmp_path):
    ctx, outputs = views(tmp_path, "<table><tr><td>5</td></tr><div>Values in mg/kg</div></table>")
    assert "W_HTML_TABLE_SPAN" in ctx.manifest.warning_codes
    for doc in outputs:
        assert "Values in mg/kg" in doc.get_text() and not doc.table


def test_mixed_containers_keep_source_order(tmp_path):
    _, outputs = views(tmp_path, "<div>Start<p>Trial</p>Mean <span>5.2</span> mg</div>"
                       "<div>6 mg</div><section>7.05</section><div>10<sup>-3</sup> M</div>")
    for doc in outputs:
        text = doc.get_text()
        cursor = 0
        for fact in ("Start", "Trial", "Mean 5.2 mg", "6 mg", "7.05", "10^(-3) M"):
            cursor = text.index(fact, cursor) + len(fact)


def test_labels_cannot_create_blocks(tmp_path):
    ctx, outputs = views(tmp_path, '<h2>Density 10<sup>-3</sup> M\n- Dose: 0 mg</h2>'
                         '<img alt="x\n# Heading"><p>End</p>')
    for doc in outputs:
        assert len(doc.find_all("h2")) == 1 and doc.h2.text == "Density 10^(-3) M - Dose: 0 mg"
        assert not doc.h1 and not doc.li
    mm = build_multimodal_content(ctx.document)
    assert not any("\n# Heading" in b.get("text", "") for b in mm)


def test_code_fence_ownership(tmp_path):
    _, outputs = views(tmp_path, "<pre>start\n" + chr(96) * 5 + "\n# Dose 1 mg</pre><p>Tail</p>")
    for doc in outputs:
        assert not doc.h1 and "# Dose 1 mg" in doc.pre.text and doc.p.text == "Tail"


def test_empty_ordinal_disclosed(tmp_path):
    ctx, _ = views(tmp_path, "<ol><li>A</li><li></li><li>C</li></ol>")
    assert "W_HTML_LIST_RENDERING" in ctx.manifest.warning_codes


def test_decorative_image_and_nested_definition(tmp_path):
    ctx, outputs = views(tmp_path, '<dl><dt>Range</dt><dd><ul><li>5 mg</li><li>10 mg</li></ul></dd></dl>'
                         '<p>Value<img alt=""> continues</p>')
    assert "W_HTML_DEFINITION_GROUP" in ctx.manifest.warning_codes
    for doc in outputs:
        assert "[image]" not in doc.get_text()
        assert "Value continues" in doc.get_text()


def test_local_asset_boundary(tmp_path, monkeypatch):
    bad = tmp_path / "other.png"
    bad.write_bytes(b"unrelated content")
    good = tmp_path / "plot.png"
    good.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 12)
    assert html._extract_image_bytes(bad.name, tmp_path / "index.html") is None
    assert html._extract_image_bytes(good.name, tmp_path / "index.html") == good.read_bytes()
    monkeypatch.setattr(html, "_MAX_LOCAL_IMAGE_BYTES", 15)
    assert html._extract_image_bytes(good.name, tmp_path / "index.html") is None


def test_document_image_budget(tmp_path, monkeypatch):
    payload = b"\x89PNG\r\n\x1a\n" + b"\0" * 12
    (tmp_path / "plot.png").write_bytes(payload)
    monkeypatch.setattr(html, "_MAX_DOCUMENT_IMAGE_BYTES", len(payload) * 2)
    ctx, _ = views(tmp_path, '<img alt="chart" src="plot.png">' * 30)
    assert sum(len(a.image_bytes or b"") for a in ctx.document.assets) == 2 * len(payload)
    assert len([b for b in build_multimodal_content(ctx.document) if b["type"] == "image"]) == 2


@pytest.mark.parametrize("src,expected", [
    ("<h2>Concentration</h2><div>mg/L</div><p>5</p>", "Concentration mg/L 5"),
    ("<p>5</p><div>mg</div>", "5 mg"),
    ("<div>Dose</div><div>5</div><div>mg</div>", "Dose 5 mg"),
    ("<section><p>Intro</p>1<code>2</code>.3 mg</section>", "Intro 12.3 mg"),
    ("<p>&#8203; &gt; 2 mg</p>", "> 2 mg"),
    ("<ul><li>&#8203; &gt; 2 mg</li></ul>", "> 2 mg"),
    ("<p>&lt;!-- Dose 2 --&gt;</p>", "<!-- Dose 2 -->"),
])
def test_review_boundaries(tmp_path, src, expected):
    _, docs = views(tmp_path, src)
    for doc in docs:
        assert " ".join(doc.get_text().split()) == expected


@pytest.mark.parametrize("marker", ["=", "_ _ _", "|---|---|", ":---|---", "-:|-:", ":-:|:-:"])
def test_literal_continuation(marker):
    doc = BeautifulSoup(_READER.render("Dose|Limit\n" + html.literal_line(marker)), "html.parser")
    assert not doc.find(["table", "hr", "h1", "h2"])
    assert marker in doc.get_text()


def test_image_label_path_separation(tmp_path):
    (tmp_path / "two words.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    ctx, docs = views(tmp_path, r'<img alt="X\](sample.png)" src="two&#10;words.png">'
                               '<img alt="example" src="DATA:image/png;base64,AAAA">')
    assert all(not doc.img and "AAAA" not in doc.text for doc in docs)
    assert all(asset.image_bytes is None for asset in ctx.document.assets)
    assert "AAAA" not in ctx.document.model_dump_json()


@pytest.mark.parametrize("first,headers", [
    ("<td>5 mg</td>", []), ('<th scope="row">5 mg</th>', []),
    ("<th>Value</th>", [0]),
])
def test_html_header_semantics(tmp_path, first, headers):
    ctx, docs = views(tmp_path, "<table><tr>" + first + "</tr><tr><td>7 mg</td></tr>"
                      "<tr><th>Second group</th></tr><tr><td>9 mg</td></tr></table>")
    td = next(b.table_data for b in ctx.document.blocks if b.table_data)
    assert td.header_rows == headers
    assert all(c.metadata["header_rows"] == headers for c in ctx.chunks)
    for doc in docs:
        assert doc.text.count("Second group") == doc.text.count("7 mg") == 1
        if not headers:
            assert doc.text.count("5 mg") == 1 and doc.find("td").text == "5 mg"


def test_html_multirow_header_gfm(tmp_path):
    ctx, docs = views(tmp_path, "<table><thead><tr><th>Dose</th></tr><tr><th>mg</th></tr></thead>"
                      "<tr><td>12</td></tr><tr><td>14</td></tr></table>")
    assert all(c.metadata["header_rows"] == [0, 1] for c in ctx.chunks)
    for doc in docs:
        assert doc.find("th").text == "Dose"
        assert doc.find("td").text == "mg"
        assert doc.text.count("12") == doc.text.count("14") == 1


def test_document_repetition_budget(tmp_path, monkeypatch):
    from aksharamd.plugins.chunkers import table_splitter

    monkeypatch.setattr(table_splitter, "_MAX_REPEATED_HEADER_CHARS", 150)
    table = "<table><tr><th>Dose</th></tr>" + "<tr><td>5 mg</td></tr>" * 6 + "</table>"
    ctx, _ = views(tmp_path, "<h2>Trial</h2>" + table * 8)
    chunks = ctx.chunks
    assert "Trial" in chunks[0].content
    assert sum(c.content.count("5 mg") for c in chunks) == 48
    assert any(c.metadata.get("heading_context_omitted") and c.heading is None for c in chunks)
    assert sum(c.content.count("Dose") for c in chunks) <= 13
    assert chunks[-1].content.count("5 mg") == 6 and chunks[-1].metadata["over_budget"]
    assert not chunks[-1].metadata.get("oversize_row")
    assert [c.content for c in SemanticChunker(max_tokens=4).execute(ctx).chunks] == [c.content for c in chunks]


def test_caption_budget_includes_blank_header(tmp_path):
    caption = "Long scientific context " * 32
    table = "<table><caption>" + caption + "</caption>" + "<tr><td>5 mg</td></tr>" * 20 + "</table>"
    ctx, _ = views(tmp_path, table)
    chunk, = ctx.chunks
    assert chunk.content.count("5 mg") == 20 and chunk.content.count("scientific") == 32
    assert chunk.metadata["over_budget"] and "oversize_row" not in chunk.metadata


@pytest.mark.parametrize("limit,expected", [(5, 0), (6, 1), (11, 1), (12, 2)])
def test_document_grid_budget(tmp_path, monkeypatch, limit, expected):
    monkeypatch.setattr(html, "_MAX_DOCUMENT_SLOTS", limit)
    table = '<table><tr><td colspan="3">Dose</td></tr><tr><td>5 mg</td></tr></table>'
    ctx, outputs = views(tmp_path, "<section>" + table + "</section><div>" + table + "</div>")
    assert sum(bool(b.table_data) for b in ctx.document.blocks) == expected
    assert ("W_HTML_TABLE_SPAN" in ctx.manifest.warning_codes) == (expected < 2)
    assert all(doc.text.count("5 mg") == 2 for doc in outputs)


def test_embedded_asset_screening(tmp_path):
    import base64

    for data, accepted in [(b"unrelated", False), (b"\x89PNG\r\n\x1a\n" + bytes(8), True)]:
        token = base64.b64encode(data).decode("ascii")
        ctx, docs = views(tmp_path, f'<img alt="Dose" src="data:image/png;base64,{token}">')
        assert bool(ctx.document.assets[0].image_bytes) is accepted
        assert all(token not in doc.text and "Dose" in doc.text for doc in docs)
