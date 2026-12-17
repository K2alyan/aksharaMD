"""Bound repeated rendering work without depending on tokenizer or wall time."""
from __future__ import annotations

import pytest

from aksharamd.context import CompilationContext
from aksharamd.models.block import Block
from aksharamd.models.document import Document
from aksharamd.models.table import TableCell, TableData
from aksharamd.plugins.chunkers import semantic, table_splitter
from aksharamd.renderers import table_markdown


@pytest.mark.parametrize("budget,expected_chunks", [(40, 32), (4096, 1)])
def test_table_cells_render_once_per_chunking_pass(monkeypatch, budget, expected_chunks):
    table = TableData(
        row_count=64, column_count=4, header_rows=[0],
        cells=[TableCell(row=r, column=c, text=f"x{r}:{c}") for r in range(64) for c in range(4)],
    )
    block = Block.from_table(table, index=0)
    doc = Document(source="synthetic.csv", blocks=[block])
    doc.compute_id()
    ctx = CompilationContext(source=doc.source, document=doc)
    rendered = 0
    original = table_markdown._render_cell_text

    def observe(text):
        nonlocal rendered
        rendered += 1
        return original(text)

    def tokens(text):
        return len(text.split())

    monkeypatch.setattr(table_markdown, "_render_cell_text", observe)
    monkeypatch.setattr(semantic, "count_tokens", tokens)
    monkeypatch.setattr(table_splitter, "count_tokens", tokens)
    chunks = semantic.SemanticChunker(max_tokens=budget).execute(ctx).chunks
    assert len(chunks) == expected_chunks
    assert chunks[-1].content.endswith("| x63:0 | x63:1 | x63:2 | x63:3 |")
    assert rendered <= len(table.cells)


def test_chunk_slices_preserve_sparse_headers_spans_and_escaping(monkeypatch):
    table = TableData(
        row_count=5, column_count=2, header_rows=[2, 0],
        cells=[
            TableCell(row=0, column=0, text="Rate|mg", column_span=2),
            TableCell(row=1, column=0, text="Context"),
            TableCell(row=2, column=0, text="Dose"),
            TableCell(row=2, column=1, text="Day"),
            TableCell(row=3, column=1, text="Mon\r\nAM"),
            TableCell(row=4, column=0, text="0.01"),
        ],
    )
    block = Block.from_table(table, index=0)
    doc = Document(source="synthetic.xlsx", blocks=[block])
    ctx = CompilationContext(source=doc.source, document=doc)
    for module in (semantic, table_splitter):
        monkeypatch.setattr(module, "count_tokens", len)
    first, second = semantic.SemanticChunker(max_tokens=1).execute(ctx).chunks
    top = "| Rate\\|mg |   |\n"
    header = "| Dose | Day |\n| --- | --- |\n"
    assert first.content == top + "| Context |   |\n" + header + "|   | Mon AM |"
    assert second.content == top + header + "| 0.01 |   |"
    assert [(c.metadata["row_start"], c.metadata["row_end"]) for c in (first, second)] == [(0, 3), (4, 4)]
    assert second.metadata["oversize_row"] and second.metadata["over_budget"]
    assert second.token_count == len(second.content)
    assert second.block_ids == [block.id]
