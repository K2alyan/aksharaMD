"""A feed source link and the first entry must have distinct block identities."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.models.block import Block, BlockType
from aksharamd.plugins.parsers.data import FeedParser

LINK = "https://example.invalid/news"


def _feed(tmp_path, suffix, description, date):
    if suffix == "rss":
        desc = f"<description>{description}</description>" if description else ""
        text = (
            f'<rss version="2.0"><channel><title>News</title>{desc}<link>{LINK}</link>'
            f"<item><pubDate>{date}</pubDate><description>Summary</description></item></channel></rss>"
        )
    else:
        desc = f"<subtitle>{description}</subtitle>" if description else ""
        text = (
            f'<feed xmlns="http://www.w3.org/2005/Atom"><title>News</title>{desc}<link href="{LINK}"/>'
            f"<entry><updated>{date}</updated><summary>Summary</summary></entry></feed>"
        )
    path = tmp_path / f"input.{suffix}"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("suffix", ["rss", "atom"])
@pytest.mark.parametrize("description", ["", "News description"])
def test_feed_source_position(tmp_path, suffix, description):
    date = "Fri, 05 Dec 2025 12:00:00 GMT" if suffix == "rss" else "2025-12-05T12:00:00Z"
    path = _feed(tmp_path, suffix, description, date)
    ctx = CompilationContext(source=str(path), output_dir=str(tmp_path / "out"))
    blocks = FeedParser().execute(ctx).document.blocks
    expected = ["News", *([description] if description else []), f"Source: {LINK}", date, "Summary"]
    assert [b.content for b in blocks] == expected
    assert [b.index for b in blocks] == list(range(len(blocks)))


@pytest.mark.parametrize("suffix", ["rss", "atom"])
def test_exported_source_and_matching_entry_metadata_have_distinct_ids(tmp_path, suffix):
    # Feedparser preserves an unparseable date as text. A repeated label must
    # still identify two separate positions, even after compiler normalization.
    label = f"Source: {LINK}"
    path = _feed(tmp_path, suffix, "", label)
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    document = json.loads((Path(ctx.output_dir) / "document.json").read_text(encoding="utf-8"))
    metadata = [block for block in document["blocks"] if block["type"] == "metadata"]
    assert [b["content"] for b in metadata] == [label, label]
    assert [b["index"] for b in metadata] == [1, 2]
    assert [b["id"] for b in metadata] == [
        Block(type=BlockType.METADATA, content=label, index=i).id for i in (1, 2)
    ]
