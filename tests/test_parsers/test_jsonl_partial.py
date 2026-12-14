"""Mixed records must not disappear silently during JSON Lines compilation."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler


def compile_lines(path, text):
    path.write_bytes(text.encode("utf-8"))
    ctx = Compiler(output_dir=str(path.parent / "out")).compile(str(path))
    assert not ctx.validation.errors
    out = Path(ctx.output_dir)
    issues = json.loads((out / "validation.json").read_text(encoding="utf-8"))["issues"]
    return ctx, issues, (out / "document.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("suffix", ["jsonl", "ndjson"])
def test_mixed_records_disclose_omissions_without_leaking_content(tmp_path, suffix):
    path = tmp_path / f"records.{suffix}"
    clean, _, expected = compile_lines(path, '{"n": 0}\n{"n": -7}\n')
    ctx, issues, markdown = compile_lines(
        path, '\r\n{"n": 0}\r\n \t\r\n{"PRIVATE_MARKER":\r\n{"n": -7}\r\nbad-tail',
    )
    (warning,) = [issue for issue in issues if issue["code"] == "W_PARSE_PARTIAL"]
    assert not any(issue["code"] == "W_PARSE_FALLBACK" for issue in issues)
    assert warning["metadata"] == {
        "parser": "jsonl_parser",
        "source_format": suffix,
        "record_total": 4,
        "failed_record_count": 2,
        "error_location": "file line 4",
        "exception_class": "JSONDecodeError",
        "warning_maturity": "candidate",
    }
    assert "2 of 4" in warning["message"] and "line 4" in warning["message"]
    assert "PRIVATE_MARKER" not in json.dumps(issues)
    assert "bad-tail" not in json.dumps(issues)
    assert markdown == expected
    assert '"n": 0' in markdown and '"n": -7' in markdown
    assert ctx.manifest.readiness_score == clean.manifest.readiness_score
    assert ctx.manifest.quality_band == clean.manifest.quality_band


@pytest.mark.parametrize("text,expected", [
    ("null\nfalse\n0\n", []),
    ("broken\ninvalid\n", ["W_PARSE_FALLBACK"]),
    ("broken\nfalse\n", ["W_PARSE_PARTIAL"]),
    ("0\n" * 12 + "broken", ["W_PARSE_PARTIAL"]),
])
def test_parse_warning_partition(tmp_path, text, expected):
    _, issues, _ = compile_lines(tmp_path / "input.jsonl", text)
    assert [i["code"] for i in issues if i["code"].startswith("W_PARSE_")] == expected
