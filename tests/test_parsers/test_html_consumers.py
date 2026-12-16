"""HTML consumers must share structural fallbacks without a document-global counter."""
from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers import html, legacy_office, rst


def test_rst_grid_limit_visible(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "_MAX_DOCUMENT_SLOTS", 3)
    path = tmp_path / "sample.rst"
    path.write_text(
        "Dose\n====\n\n+-------+-------+\n| A     | B     |\n+=======+=======+\n"
        "| 1     | 2 mg  |\n+-------+-------+\n", encoding="utf8",
    )
    ctx = rst.RSTParser().execute(CompilationContext(source=str(path)))
    assert any("2 mg" in b.content and b.metadata.get("table_span_fallback") for b in ctx.document.blocks)
    assert "W_HTML_TABLE_SPAN" in [i.code for i in ctx.validation.issues]


def test_converted_office_grid_limit_visible(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "_MAX_DOCUMENT_SLOTS", 2)
    path = tmp_path / "converted.html"
    path.write_text("<table><tr><td>Dose</td><td>&gt; 2 mg</td></tr></table>" * 2, encoding="utf8")
    for _ in range(2):
        blocks = legacy_office._html_to_blocks(path)
        assert blocks[0].table_data and blocks[1].metadata["table_span_fallback"]
        assert "> 2 mg" in blocks[1].content


def test_safe_html_avoids_neighboring_images(tmp_path):
    path = tmp_path / "input.html"
    path.write_text('<img src="figure.png" alt="Graph">', encoding="utf8")
    (tmp_path / "figure.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(8))
    ctx = html.HTMLParser().execute(CompilationContext(source=str(path), safe_mode=True))
    assert ctx.document.assets[0].image_bytes is None
    assert ctx.document.blocks[0].content == "Graph"


def test_safe_rst_disables_external_directives(tmp_path, monkeypatch):
    import docutils.core

    def observe(text, *, writer, settings_overrides):
        assert settings_overrides["file_insertion_enabled"] is False
        assert settings_overrides["raw_enabled"] is False
        return b'<main><img src="figure.png" alt="Graph"></main>'

    monkeypatch.setattr(docutils.core, "publish_string", observe)
    path = tmp_path / "example.rst"
    path.write_text("Document", encoding="utf8")
    (tmp_path / "figure.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(8))
    ctx = rst.RSTParser().execute(CompilationContext(source=str(path), safe_mode=True))
    assert ctx.document.assets[0].image_bytes is None
    assert ctx.document.blocks[0].content == "Graph"
