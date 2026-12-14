"""Synthetic RSS and Atom contracts for the entry window."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler


@pytest.mark.parametrize("suffix", ["rss", "atom"])
@pytest.mark.parametrize("count", [49, 50, 51])
def test_entry_window(tmp_path, suffix, count):
    if suffix == "rss":
        items = "".join(f"<item><title>PRIVATE {i}</title></item>" for i in range(count))
        data = f'<rss version="2.0"><channel><title>News</title>{items}</channel></rss>'
    else:
        items = "".join(f"<entry><title>PRIVATE {i}</title></entry>" for i in range(count))
        data = f'<feed xmlns="http://www.w3.org/2005/Atom"><title>News</title>{items}</feed>'
    path = tmp_path / f"input.{suffix}"
    path.write_text(data, encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    assert ctx.document.metadata["entries"] == count
    # The compiler can coalesce adjacent headings. Check all retained text in order.
    assert " ".join(b.content for b in ctx.document.blocks[1:]) == " ".join(
        f"PRIVATE {i}" for i in range(min(count, 50))
    )
    out = Path(ctx.output_dir)
    issues = json.loads((out / "validation.json").read_text(encoding="utf-8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_FEED_ENTRY_LIMIT"]
    assert ctx.manifest.warning_codes.count("W_FEED_ENTRY_LIMIT") == len(warnings)
    if count <= 50:
        assert not warnings
        return
    (warning,) = warnings
    assert "PRIVATE" not in json.dumps(warning)
    assert warning["message"] in ctx.manifest.warnings
    assert warning["metadata"] == {
        "parser": "feed_parser",
        "entry_limit": 50,
        "available_entry_count": count,
        "omitted_entry_count": count - 50,
        "warning_maturity": "candidate",
    }
