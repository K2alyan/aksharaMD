"""Preserve numeric list markers in structured content and Markdown source."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.models.block import BlockType


@pytest.mark.parametrize(
    "markup,expected",
    [
        ('<ol start="17"><li>A</li><li>B</li></ol>', "17. A\n18. B"),
        ('<ol start="0"><li>A</li><li value="-3">B</li><li>C</li></ol>', "0. A\n-3. B\n-2. C"),
        ("<ol reversed><li>A</li><li>B</li><li>C</li></ol>", "3. A\n2. B\n1. C"),
        (
            '<ol reversed start="&#9;+8&#10;"><li>A</li><li value="0">B</li><li>C</li></ol>',
            "8. A\n0. B\n-1. C",
        ),
        (
            '<ol reversed><li>A<ol start="9"><li>X</li><li>Y</li></ol></li><li>B</li></ol>',
            "2. A\n  9. X\n  10. Y\n1. B",
        ),
        ('<ol><li value="7"></li><li>B</li></ol>', "8. B"),
        ('<ul start="7" reversed><li value="10">A</li><li>B</li></ul>', "- A\n- B"),
        ('<ol start="3.5"><li>A</li><li value="1_0">B</li></ol>', "1. A\n2. B"),
        ('<ol start="9"><li>A</li><li value="99t">B</li></ol>', "9. A\n10. B"),
        (
            '<ol start="DIGITS"><li>A</li><li value="DIGITS">B</li></ol>',
            "1. A\n2. B",
        ),
    ],
    ids=[
        "start",
        "zero-negative",
        "reversed",
        "reversed-reset",
        "nested",
        "empty",
        "unordered",
        "invalid",
        "invalid-reset",
        "oversized",
    ],
)
def test_list_markers(tmp_path, markup, expected):
    path = tmp_path / "input.html"
    markup = markup.replace("DIGITS", "9" * 5000)
    path.write_text(f"<html><body>{markup}</body></html>", encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    out = Path(ctx.output_dir)
    document = json.loads((out / "document.json").read_text(encoding="utf-8"))
    assert [b["content"] for b in document["blocks"] if b["type"] == "list"] == [expected]
    assert [b.content for b in ctx.document.blocks if b.type == BlockType.LIST] == [expected]
    assert expected in (out / "document.md").read_text(encoding="utf-8")
