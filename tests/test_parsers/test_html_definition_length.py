"""HTML definition length must not erase a labelled measurement."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler


@pytest.mark.parametrize("size", [199, 200, 201, 4096])
@pytest.mark.parametrize("neighbour", [False, True])
def test_definition_retains_long_value_and_source_order(tmp_path, size, neighbour):
    before = "<dt>Run</dt><dd>R7</dd>" if neighbour else ""
    after = "<dt>Batch</dt><dd>Q2</dd>" if neighbour else ""
    value = "Calibration ".ljust(size - 10, "x") + " -17.25 mg"
    assert len(value) == size
    html = f"<html><body><dl>{before}<dt>Reading</dt><dd><em>{value}</em></dd>{after}</dl></body></html>"
    source = tmp_path / "sample.html"
    source.write_text(html, encoding="utf8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    root = Path(ctx.output_dir)
    document = json.loads((root / "document.json").read_text(encoding="utf8"))
    (group,) = [b["key_value_group"] for b in document["blocks"] if b.get("key_value_group")]
    expected = [("Reading", value)]
    if neighbour:
        expected = [("Run", "R7"), *expected, ("Batch", "Q2")]
    assert [(e["key"], e["value"]) for e in group["entries"]] == expected
    assert group["extraction_method"] == "html.definition_list"
    markdown = (root / "document.md").read_text(encoding="utf8")
    assert markdown.count("-17.25 mg") == 1
    assert "Reading" in markdown
