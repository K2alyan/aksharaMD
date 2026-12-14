"""Traversal limits describe stopped visits, not inferred lost elements."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.models.block import BlockType


def compile_xml(tmp_path, text, expected):
    source = tmp_path / "source.xml"
    source.write_text(text, encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    issues = json.loads((Path(ctx.output_dir) / "validation.json").read_text(encoding="utf-8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_XML_EXTRACTION_LIMIT"]
    assert ctx.manifest.warning_codes.count("W_XML_EXTRACTION_LIMIT") == len(warnings)
    if expected:
        (warning,) = warnings
        assert "PRIVATE" not in json.dumps(warning)
        assert warning["message"] in ctx.manifest.warnings
        assert warning["metadata"] == {"parser": "xml_parser", "warning_maturity": "candidate", **expected}
    else:
        assert not warnings
    return ctx.document.blocks


@pytest.mark.parametrize("children", [248, 249, 250])
def test_block_limit_counts_root_heading(tmp_path, children):
    text = "<r>" + "".join(f"<v>PRIVATE{i}</v>" for i in range(children)) + "</r>"
    blocks = compile_xml(tmp_path, text, {"block_limit": 250} if children > 249 else {})
    assert blocks[-1].content == f"v: PRIVATE{min(children, 249) - 1}"


@pytest.mark.parametrize("depth", [49, 50, 51])
def test_depth_limit_root_is_zero(tmp_path, depth):
    text = "<r>" * depth + "<v>PRIVATE</v>" + "</r>" * depth
    blocks = compile_xml(tmp_path, text, {"depth_limit": 50} if depth > 50 else {})
    assert any(b.content == "v: PRIVATE" for b in blocks) == (depth <= 50)


@pytest.mark.parametrize("size", [2000, 2001])
def test_leaf_limit_includes_tag_prefix(tmp_path, size):
    value = "PRIVATE".ljust(size - 3, "a")
    blocks = compile_xml(
        tmp_path, f"<r><v>{value}</v></r>", {"leaf_character_limit": 2000} if size > 2000 else {}
    )
    assert blocks[-1].content == ("v: " + value)[:2000]


@pytest.mark.parametrize("size", [8000, 8001])
def test_raw_fallback_and_leaf_clipping(tmp_path, size):
    text = "<v>" + "PRIVATE".ljust(size - 7, "a") + "</v>"
    expected = {"leaf_character_limit": 2000}
    if size > 8000:
        expected["raw_character_limit"] = 8000
    blocks = compile_xml(tmp_path, text, expected)
    assert blocks[-1].type == BlockType.CODE_BLOCK
    assert blocks[-1].content == text[:8000]
