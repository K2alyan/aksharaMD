"""Check that literal item markers and order survive intervening HTML containers."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler


@pytest.mark.parametrize(
    "markup,expected",
    [
        (
            '<ul><li>Before<div><ol start="17"><li>X</li><li>Y</li></ol></div>After</li></ul>',
            "- Before\n\n  17. X\n  18. Y\n\n  After",
        ),
        (
            "<ul><li><ul><li>First</li></ul>Last</li><li>Next</li></ul>",
            "-\n  - First\n\n  Last\n- Next",
        ),
        (
            "<ul><li>A<section>B <b>C</b><ul><li>D</li></ul>E<!--ignore-->"
            "<div><ol reversed><li>F</li><li>G</li></ol>H</div></section>I</li></ul>",
            "- A B C\n  - D\n\n  E\n\n  2. F\n  1. G\n\n  H I",
        ),
        (
            "<ul><li>A<div><ul></ul></div>B</li></ul>",
            "- A B",
        ),
    ],
)
def test_wrapped_list_order(tmp_path, markup, expected):
    source = tmp_path / "list.html"
    source.write_text(markup, encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    output = Path(ctx.output_dir)
    document = json.loads((output / "document.json").read_text(encoding="utf-8"))
    assert [b["content"] for b in document["blocks"] if b["type"] == "list"] == [expected]
    assert expected in (output / "document.md").read_text(encoding="utf-8")
