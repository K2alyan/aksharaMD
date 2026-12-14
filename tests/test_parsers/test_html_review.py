"""Synthetic review regressions for definition and list boundaries."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.plugins.parsers.html import _MAX_DEPTH, HTMLParser


def parse(tmp_path: Path, markup: str) -> CompilationContext:
    source = tmp_path / "review.html"
    source.write_text(markup, encoding="utf-8")
    ctx = CompilationContext(source=str(source), output_dir=str(tmp_path / "out"))
    return HTMLParser().execute(ctx)


@pytest.mark.parametrize(
    "definition, expected",
    [
        ("Before<div>23 mg</div>After", ["Before", "23 mg", "After"]),
        ("<div>before<section><p>Dose</p>-12 mg</section>after</div>",
         ["before", "Dose", "-12 mg", "after"]),
        ("Before<template>HIDDEN</template>After", ["Before After"]),
        ("<div><template><p>HIDDEN</p></template>0</div>", ["0"]),
    ],
)
def test_shared_definition_wrappers(tmp_path, definition, expected):
    markup = f"<dl><dt>Alpha</dt><dt>Beta</dt><dd>{definition}</dd></dl>"
    ctx = parse(tmp_path, markup + "<div>noise</div>")
    assert [b.content for b in ctx.document.blocks] == ["Alpha", "Beta", *expected]


@pytest.mark.parametrize("levels", [_MAX_DEPTH, _MAX_DEPTH + 1, 1050])
def test_wrapped_list_has_bounded_depth(tmp_path, levels):
    markup = "<ul><li><div>" * levels + "-12 mg" + "</div></li></ul>" * levels
    ctx = parse(tmp_path, markup + "<p>Tail</p>")
    first, tail = ctx.document.blocks
    assert first.content.count("-12 mg") == 1
    assert tail.content == "Tail"
    assert len(first.content) < 2 * _MAX_DEPTH**2
    issues = [i for i in ctx.validation.issues if i.code == "W_HTML_LIST_DEPTH"]
    assert len(issues) == int(levels > _MAX_DEPTH)
    assert all("-12" not in i.message for i in issues)


@pytest.mark.parametrize("span, expected", [("0", 2), ("2", 2), ("90", 2), ("-1", 1), ("bad", 1)])
def test_span_stays_inside_source_group(tmp_path, span, expected):
    ctx = parse(tmp_path, f"""
        <table>
          <tbody><tr><td rowspan="{span}">Batch</td><td>2</td></tr>
                 <tr><td>3</td></tr></tbody>
          <tbody><tr><td>New</td><td>4</td></tr></tbody>
        </table>
    """)
    table = ctx.document.blocks[0].table_data
    assert table.row_count == 3 and table.column_count == 2
    assert table.cells[0].row_span == expected
    assert [(c.row, c.column, c.text) for c in table.cells[2:]] == [
        (1, expected - 1, "3"), (2, 0, "New"), (2, 1, "4"),
    ]


def test_template_cannot_supply_title_or_assets(tmp_path):
    ctx = parse(tmp_path, '<template><title>Inert</title><img src="unused"></template>'
                '<title>Visible</title><p>Visible data</p>')
    assert ctx.document.title == "Visible"
    assert not ctx.document.assets


def test_list_limit_reported_once_without_content(tmp_path):
    nested = "<ol><li>" * 101 + "PRIVATE" + "</li></ol>" * 101
    source = tmp_path / "lists.html"
    source.write_text(nested * 2, encoding="utf-8")
    out = tmp_path / "out"
    ctx = Compiler(output_dir=str(out)).compile(str(source))
    assert not ctx.validation.errors
    issues = json.loads((out / "validation.json").read_text(encoding="utf-8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_HTML_LIST_DEPTH"]
    assert len(warnings) == ctx.manifest.warning_codes.count("W_HTML_LIST_DEPTH") == 1
    assert "PRIVATE" not in json.dumps(warnings)
    assert (out / "document.md").read_text(encoding="utf-8").count("PRIVATE") == 2
