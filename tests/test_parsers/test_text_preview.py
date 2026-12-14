"""A full first paragraph may exceed the prose budget. Keep a labelled prefix."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.models.block import BlockType
from aksharamd.plugins.parsers.text import TextParser


@pytest.mark.parametrize("size", [49_999, 50_000, 50_001, 55_000])
def test_large_first_paragraph_boundary(tmp_path, size):
    text = "Readings -17 mg. ".ljust(size, "x")
    source = tmp_path / "probe.txt"
    source.write_bytes(text.encode())
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(source))
    assert not ctx.validation.errors
    (paragraph,) = [b for b in ctx.document.blocks if b.type == BlockType.PARAGRAPH]
    assert paragraph.content == text[:50_000]
    rendered = (out / "document.md").read_text(encoding="utf-8")
    assert text[:50_000] in rendered
    if size <= 50_000:
        assert "Truncated" not in rendered
        assert not ctx.document.metadata.get("truncated")
        return
    assert ctx.document.metadata["truncated"] is True
    assert f"first paragraph clipped at 50,000 of {size:,} characters" in rendered
    assert "Whole paragraphs omitted: 0" in rendered
    report = json.loads((out / "quality_assessment.json").read_text(encoding="utf-8"))
    assert report["assessment"]["disposition"] == "HOLD"


def parse(tmp_path: Path, text: str):
    source = tmp_path / "sample.txt"
    source.write_bytes(text.encode("utf-8"))
    ctx = CompilationContext(source=str(source), output_dir=str(tmp_path / "out"))
    return TextParser().execute(ctx).document


def test_structure_is_not_body_content(tmp_path):
    first = "CHAPTER One\n" + "R\u00e9sum\u00e9 " * 8000
    doc = parse(tmp_path, first.replace("\n", "\r\n") + "\r\n\r\nomitted body\n\n \n\nanother body")
    assert [b.index for b in doc.blocks] == list(range(4))
    assert "Structure" in doc.blocks[1].content
    assert doc.blocks[2].content == first[:50_000]
    assert "Whole paragraphs omitted: 2" in doc.blocks[-1].content
    assert "omitted body" not in doc.blocks[-1].content


def test_later_oversized_paragraph_still_omitted_whole(tmp_path):
    doc = parse(tmp_path, "Opening\n\n" + "x" * 50_001 + "\n\nClosing")
    assert [b.content for b in doc.blocks if b.type == BlockType.PARAGRAPH] == ["Opening"]
    assert "2 paragraphs omitted" in doc.blocks[-1].content
    assert doc.metadata["truncated"] is True


def test_large_whitespace_only_input_has_no_heading_or_clipped_body(tmp_path):
    doc = parse(tmp_path, " " * 50_001)
    assert all(b.type == BlockType.METADATA for b in doc.blocks)
    assert doc.metadata["truncated"] is False
