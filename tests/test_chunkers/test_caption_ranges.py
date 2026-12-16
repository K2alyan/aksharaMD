"""Bound captioned table retrieval by actual output, including downstream Markdown."""
from __future__ import annotations

import pytest
from markdown_it import MarkdownIt

from aksharamd.compiler import Compiler
from aksharamd.plugins.chunkers.table_splitter import RepetitionBudget, iter_table_chunks
from aksharamd.renderers.table_markdown import TableRowRenderer
from aksharamd.utils import count_tokens

CAPTION = "Table 2. Plasma concentrations (ng/mL) of compound X by cohort and time point, mean ± SD"


def _compile(tmp_path, caption, header):
    path = tmp_path / "trial.html"
    rows = "".join(f"<tr><td>S{i:03}</td><td>-5</td><td>7</td><td>2</td></tr>" for i in range(400))
    path.write_text(
        "<html><body><table>"
        + (f"<caption>{caption}</caption>" if caption else "")
        + header + rows + "</table></body></html>", encoding="utf-8",
    )
    return Compiler(output_dir=str(tmp_path / "out"), chunk_size=512, chunk_overlap=0).compile_to_string(str(path))


HEADER = "<tr><th>ID</th><th>Value</th><th>Time</th><th>Group</th></tr>"


@pytest.mark.parametrize("caption,header", [
    (CAPTION, HEADER), ("", HEADER), (CAPTION * 2, ""), ("", HEADER.replace("Value", "Units " * 20)),
])
def test_default_budget_keeps_caption_and_rows(tmp_path, caption, header):
    md, ctx = _compile(tmp_path, caption, header)
    chunks = [c for c in ctx.chunks if c.metadata.get("content_type") == "table_chunk"]
    assert md.count("| S") == 400
    print(len(chunks), max(c.token_count for c in chunks), sum(len(c.content) for c in chunks))
    assert 1 < len(chunks) < 400
    parsed = MarkdownIt("commonmark").enable("table")
    cells = []
    for chunk in chunks:
        assert chunk.token_count == count_tokens(chunk.content) <= 512
        if caption:
            assert chunk.content.startswith(caption + "\n\n")
        in_cell = False
        for token in parsed.parse(chunk.content):
            if token.type == "td_open":
                in_cell = True
            elif token.type == "td_close":
                in_cell = False
            elif token.type == "inline" and in_cell:
                cells.append(token.content)
    assert cells == [v for i in range(400) for v in (f"S{i:03}", "-5", "7", "2")]


def test_caption_charged_per_planned_range(tmp_path):
    _, ctx = _compile(tmp_path, CAPTION, HEADER)
    table = next(b.table_data for b in ctx.document.blocks if b.table_data)
    budget = RepetitionBudget()
    budget.remaining = 20_000
    parts = list(iter_table_chunks(table, 512, budget=budget))
    assert len(parts) > 1
    cost = 20_000 - budget.remaining
    unit = len(TableRowRenderer(table).prefix()) + 1
    assert unit * (len(parts) - 1) <= cost <= 2 * unit * len(parts)
    budget.remaining = unit - 1
    intact, = iter_table_chunks(table, 512, budget=budget)
    assert intact[1].count("| S") == 400
    assert budget.remaining == unit - 1
