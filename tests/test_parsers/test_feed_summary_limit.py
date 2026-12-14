"""Measure text after markup removal, within the feed window only."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.models.block import BlockType


@pytest.mark.parametrize("suffix", ["rss", "atom"])
@pytest.mark.parametrize("sizes", [[1999, 2000], [2001, 2000, 2004], [1] * 50 + [2001]])
def test_clean_summary_limits(tmp_path, suffix, sizes):
    texts = [("PRIVATE" + "x" * n)[:n] for n in sizes]
    if suffix == "rss":
        items = "".join(f"<item><description><![CDATA[<b>{t}</b>]]></description></item>" for t in texts)
        data = f'<rss version="2.0"><channel><title>Feed</title>{items}</channel></rss>'
    else:
        items = "".join(
            f'<entry><content type="html">&lt;b&gt;{t}&lt;/b&gt;</content></entry>' for t in texts
        )
        data = f'<feed xmlns="http://www.w3.org/2005/Atom"><title>Feed</title>{items}</feed>'
    path = tmp_path / f"input.{suffix}"
    path.write_text(data, encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    paras = [b.content for b in ctx.document.blocks if b.type == BlockType.PARAGRAPH]
    assert paras == [t[:2000] for t in texts[:50]]
    issues = json.loads((Path(ctx.output_dir) / "validation.json").read_text(encoding="utf-8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_FEED_SUMMARY_LIMIT"]
    assert ctx.manifest.warning_codes.count("W_FEED_SUMMARY_LIMIT") == len(warnings)
    if max(sizes[:50]) <= 2000:
        assert not warnings
        return
    (warning,) = warnings
    assert "PRIVATE" not in json.dumps(warning)
    assert warning["message"] in ctx.manifest.warnings
    assert warning["metadata"] == {
        "parser": "feed_parser",
        "character_limit": 2000,
        "clipped_summary_count": 2,
        "omitted_character_count": 5,
        "warning_maturity": "candidate",
    }
