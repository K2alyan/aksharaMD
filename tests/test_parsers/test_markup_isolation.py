"""Source isolation and runtime controls for shared markup consumers."""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from aksharamd.compiler import Compiler
from aksharamd.plugins.parsers.rst import _rst_to_html


@pytest.mark.parametrize("setting", ["file_insertion_enabled", "file-insertion-enabled"])
def test_structured_rst_ignores_config(tmp_path, monkeypatch, setting):
    pytest.importorskip("docutils")
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "docutils.conf"
    monkeypatch.setenv("DOCUTILSCONFIG", str(config))
    config.write_text(f"[general]\n{setting}: yes\nraw_enabled: yes\n", encoding="utf8")
    (tmp_path / "local.txt").write_text("SYNTHETIC_NEIGHBOR\n", encoding="utf8")
    source = "Sample 5 mg\n\n.. include:: local.txt\n\n.. raw:: html\n\n   <b>RAW_MARKER</b>\n"
    safe = BeautifulSoup(_rst_to_html(source, safe_mode=True), "html.parser").body
    assert "Sample 5 mg" in safe.get_text()
    assert "SYNTHETIC_NEIGHBOR" not in safe.get_text()
    assert safe.find("b") is None
    # A trusted, explicitly structured parse still supports local includes.
    config.write_text("[general]\nfile_insertion_enabled: no\n", encoding="utf8")
    assert "SYNTHETIC_NEIGHBOR" in _rst_to_html(source)


@pytest.mark.parametrize(("url", "fetch"), [
    ("https://example.invalid/item.html", "_fetch_url_to_temp"),
    ("s3://example/item.htm", "_fetch_s3_to_temp"),
])
def test_download_has_no_local_asset_root(tmp_path: Path, monkeypatch, url, fetch):
    path = tmp_path / "download.html"
    path.write_text('<p>Study 25 mg</p><img src="neighbor.png" alt="Graph">', encoding="utf8")
    (tmp_path / "neighbor.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(12))
    compiler = Compiler(output_dir=str(tmp_path / "out"))
    _, local = compiler.compile_to_string(str(path))
    assert local.document.assets[0].image_bytes
    monkeypatch.setattr("aksharamd.compiler." + fetch, lambda _: str(path))
    md, ctx = compiler.compile_to_string(url)
    assert not path.exists()
    assert not ctx.validation.errors
    assert "Graph" in md
    assert ctx.document.assets[0].image_bytes is None


def test_asset_attempt_limit_counts_failed_reads(tmp_path, monkeypatch):
    from aksharamd.context import CompilationContext
    from aksharamd.plugins.parsers import html

    source = tmp_path / "images.html"
    source.write_text("".join(f'<img alt="figure" src="i{n}.png">' for n in range(21)), encoding="utf8")
    attempts = []

    def record(src, *args, **kwargs):
        attempts.append(src)
        return None

    monkeypatch.setattr(html, "_extract_image_bytes", record)
    ctx = html.HTMLParser().execute(CompilationContext(source=str(source)))
    assert len(ctx.document.assets) == 21
    assert attempts == [f"i{n}.png" for n in range(20)]


def test_reject_image_before_read_or_decode(tmp_path, monkeypatch):
    from aksharamd.plugins.parsers import html

    calls = []
    monkeypatch.setattr(html._b64, "b64decode", lambda data: calls.append(data))
    assert html._extract_image_bytes("data:image/png;base64," + "A" * 300, None, remaining=4) is None
    assert not calls
    parent = tmp_path / "subdir"
    parent.mkdir()
    remote = tmp_path / "local.png"
    remote.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(12))
    for name in (str(remote), "../local.png", "C:/local.png", "//host/share/local.png", r"\\host\share\local.png"):
        assert html._extract_image_bytes(name, parent / "input.html") is None
