"""Report actual preview limits independently of record parse failures."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.models.block import BlockType


def compile_preview(tmp_path, suffix, text):
    source = tmp_path / f"records.{suffix}"
    source.write_bytes(text.encode())
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    out = Path(ctx.output_dir)
    issues = json.loads((out / "validation.json").read_text(encoding="utf-8"))["issues"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    previews = [i for i in issues if i["code"] == "W_PREVIEW_LIMIT"]
    assert len(previews) == manifest["warning_codes"].count("W_PREVIEW_LIMIT") <= 1
    if previews:
        assert previews[0]["message"] in manifest["warnings"]
        assert "PRIVATE" not in json.dumps(previews)
    return ctx, issues, previews


@pytest.mark.parametrize("size", [39_999, 40_000, 40_001])
def test_json_raw_excerpt(tmp_path, size):
    text = json.dumps("PRIVATE".ljust(size - 2, "x"))
    ctx, _, warnings = compile_preview(tmp_path, "json", text)
    (code,) = [b.content for b in ctx.document.blocks if b.type == BlockType.CODE_BLOCK]
    assert code == text[:40_000] + ("\n... (truncated)" if size > 40_000 else "")
    if size <= 40_000:
        assert not warnings
    else:
        assert warnings[0]["metadata"]["omitted_character_count"] == 1
        assert warnings[0]["metadata"]["character_basis"] == "decoded_source"


@pytest.mark.parametrize(
    "record,limit",
    [("false", 10), ('"PRIVATE"', 50), ("PRIVATE", 50)],
    ids=["structured", "string", "fallback"],
)
@pytest.mark.parametrize("extra", [0, 1])
def test_record_limit(tmp_path, record, limit, extra):
    text = (record + "\n\n") * (limit + extra)
    ctx, issues, warnings = compile_preview(tmp_path, "ndjson", text)
    assert ctx.document.metadata["records"] == limit + extra
    if not extra:
        assert not warnings
        return
    meta = warnings[0]["metadata"]
    assert meta["record_limit"] == limit
    assert meta["available_record_count"] == limit + 1
    assert meta["omitted_record_count"] == 1
    assert "omitted_character_count" not in meta
    if record == "PRIVATE":
        (fallback,) = [i for i in issues if i["code"] == "W_PARSE_FALLBACK"]
        assert "50" in fallback["message"]


@pytest.mark.parametrize("extra", [0, 1])
def test_serialized_limit_excludes_rejected_records(tmp_path, extra):
    # JSON serialization escapes non-ASCII characters. Count the actual sample.
    first = {"PRIVATE": "\u2603"}
    first["PRIVATE"] += "x" * (40_000 - len(json.dumps([first], indent=2)) + extra)
    text = "INVALID\n" + json.dumps(first)
    ctx, issues, warnings = compile_preview(tmp_path, "jsonl", text)
    assert any(i["code"] == "W_PARSE_PARTIAL" for i in issues)
    (code,) = [b.content for b in ctx.document.blocks if b.type == BlockType.CODE_BLOCK]
    assert code == json.dumps([first], indent=2)[:40_000]
    if not extra:
        assert not warnings
        return
    meta = warnings[0]["metadata"]
    assert meta["character_basis"] == "serialized_sample"
    assert meta["omitted_character_count"] == 1
    assert "omitted_record_count" not in meta


def test_joint_limits_and_partial_failure(tmp_path):
    records = [dict(PRIVATE="x" * 40_001)] + list(range(10))
    text = "INVALID\n" + "\n".join(map(json.dumps, records))
    _, issues, warnings = compile_preview(tmp_path, "jsonl", text)
    (partial,) = [i for i in issues if i["code"] == "W_PARSE_PARTIAL"]
    assert partial["metadata"]["record_total"] == 12
    meta = warnings[0]["metadata"]
    assert meta["available_record_count"] == 11
    assert meta["omitted_record_count"] == 1
    assert meta["omitted_character_count"] == len(json.dumps(records[:10], indent=2)) - 40_000
