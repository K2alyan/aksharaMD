"""D-06B. Malformed JSON clipping is a disclosed recovery limit, not a score change."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.models.block import BlockType


def _compile(tmp_path: Path, text: str, suffix: str = ".json"):
    source = tmp_path / f"example{suffix}"
    source.write_bytes(text.encode("utf-8"))
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    output = Path(ctx.output_dir)
    validation = json.loads((output / "validation.json").read_text(encoding="utf-8"))
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    issues = [issue for issue in validation["issues"] if issue["code"] == "W_PARSE_FALLBACK"]
    return ctx.document.blocks, issues, manifest


@pytest.mark.parametrize("length,fill", [(39_999, "x"), (40_000, "x"), (40_001, "x"), (40_013, "\u00e9")])
def test_malformed_json_report_and_recovered_prefix(tmp_path, length, fill):
    prefix = '{"probe":"'
    text = prefix + fill * (length - len(prefix))
    blocks, issues, manifest = _compile(tmp_path, text)
    (code,) = [b for b in blocks if b.type == BlockType.CODE_BLOCK]
    assert code.content == text[:40_000]
    (issue,) = issues
    assert manifest["warning_codes"].count("W_PARSE_FALLBACK") == 1
    assert manifest["warnings"].count(issue["message"]) == 1
    # Pre-change results for these inputs include the independent LARGE_BLOCK deduction.
    assert (manifest["readiness_score"], manifest["quality_band"]) == (84, "OK")
    expected = {
        "parser": "json_parser",
        "source_format": "json",
        "exception_class": "JSONDecodeError",
        "error_location": "line 1 col 10",
        "warning_maturity": "candidate",
    }
    if length > 40_000:
        omitted = length - 40_000
        expected.update(
            truncated=True,
            decoded_character_limit=40_000,
            original_character_count=length,
            omitted_character_count=omitted,
        )
        assert issue["message"] == (
            "Strict JSON parse failed. Raw text truncated at the limit of 40000 decoded characters "
            f"(original {length}, omitted {omitted})."
        )
    else:
        assert issue["message"] == "Strict JSON parse failed; content preserved as raw text."
    # Exact fields and message prevent input snippets or decoder messages from leaking.
    assert issue["metadata"] == expected


def test_valid_large_json_keeps_existing_excerpt(tmp_path):
    text = json.dumps({"value": "a" * 40_001})
    blocks, issues, manifest = _compile(tmp_path, text)
    assert not issues
    assert "W_PARSE_FALLBACK" not in manifest["warning_codes"]
    (code,) = [b for b in blocks if b.type == BlockType.CODE_BLOCK]
    assert code.content == text[:40_000] + "\n... (truncated)"


def test_jsonl_keeps_record_based_fallback(tmp_path):
    _, issues, manifest = _compile(tmp_path, "invalid\n" + "x" * 40_001, ".jsonl")
    (issue,) = issues
    assert issue["message"] in manifest["warnings"]
    assert issue["message"] == (
        "Strict JSONL parse failed on every non-empty record; content preserved as raw text-per-line."
    )
    assert issue["metadata"]["failed_record_count"] == 2
    assert "truncated" not in issue["metadata"]
