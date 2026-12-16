"""Greedy row-range splitting for table-aware chunking."""
from __future__ import annotations

from collections.abc import Iterator
from typing import NamedTuple

from ...models.block import Block
from ...models.table import ExtractionMethod, TableData
from ...renderers.table_markdown import TableRowRenderer, repeated_headers
from ...utils import count_tokens

# Bound the aggregate cost of even an oversized or repeated multi-row header.
_MAX_REPEATED_HEADER_CHARS = 8_000_000


class RepetitionBudget:
    """One per document. Charge before reproducing optional context."""

    def __init__(self) -> None:
        self.remaining = _MAX_REPEATED_HEADER_CHARS

    def reserve(self, chars: int) -> bool:
        if chars > self.remaining:
            return False
        self.remaining -= chars
        return True


class TableRangePlan(NamedTuple):
    """A planned row range for one table chunk.

    oversize is True when the range contains exactly one body row that alone
    exceeds the token budget. The chunk is emitted intact; estimated_tokens
    records the measured cost so callers can surface this in chunk metadata.
    """
    row_start: int
    row_end: int
    oversize: bool = False
    estimated_tokens: int = 0


def _relevant_source_pages(
    td_meta: dict,
    row_start: int,
    row_end: int,
) -> list[int] | None:
    """Return source pages that contributed to [row_start, row_end].

    For stitched PDF tables with page_row_ranges metadata, this narrows the
    list to only pages whose rows overlap the requested range — avoiding
    the situation where a body-only chunk carries the page numbers of every
    page in the full stitched table.
    """
    page_row_ranges = td_meta.get("page_row_ranges", [])
    if not page_row_ranges:
        return td_meta.get("source_pages")
    relevant = [
        entry["page"]
        for entry in page_row_ranges
        if entry["row_start"] <= row_end and entry["row_end"] >= row_start
    ]
    return relevant if relevant else td_meta.get("source_pages")


def split_table_into_ranges(
    table: TableData,
    max_tokens: int,
) -> list[TableRangePlan]:
    """Return TableRangePlan list covering all body rows.

    The first range starts at 0 (includes the header rows). Subsequent ranges
    start at their first body row; the renderer prepends the header when
    rendering body-only slices.

    Single-row groups that exceed the token budget are emitted with
    oversize=True rather than dropped or split further.
    """
    return _plan_ranges(TableRowRenderer(table), max_tokens)


def iter_table_chunks(
    table: TableData, max_tokens: int, *, budget: RepetitionBudget | None = None,
) -> Iterator[tuple[TableRangePlan, str]]:
    """Use one display grid for both planning and emitting a table's chunks."""
    renderer = TableRowRenderer(table)
    for plan in _plan_ranges(renderer, max_tokens, budget):
        yield plan, renderer.render(plan.row_start, plan.row_end)


def _html_ranges(
    renderer: TableRowRenderer, whole: str, prefix: str, prefix_tokens: int,
    max_tokens: int, budget: RepetitionBudget,
) -> list[TableRangePlan] | None:
    """Plan by rendered rows, charging for verification and output per range."""
    # Only complete prefixes preserve caption units and header ownership.
    # HTML headers are contiguous and scalar line breaks are normalized.
    per_range = 2 * (len(prefix) + 1)
    capacity = min(4 * len(whole), budget.remaining) // per_range
    if capacity < 2 or not whole.startswith(prefix + "\n"):
        return None
    first = renderer.last_header + 1
    lines = whole[len(prefix) + 1:].split("\n")
    if len(lines) != renderer.table.row_count - first:
        return None

    groups = []
    start = first
    cost = prefix_tokens
    # Connected row spans must travel together, even when successive
    # labels in different columns overlap by just one row.
    ends: dict[int, int] = {}
    for cell in renderer.table.cells:
        if cell.row_span > 1:
            end = cell.row + cell.row_span - 1
            if cell.row < first <= end or end >= renderer.table.row_count:
                return None
            ends[cell.row] = max(ends.get(cell.row, cell.row), end)
    cursor = first
    while cursor < renderer.table.row_count:
        row = last = cursor
        tokens = 0
        while cursor <= last:
            last = max(last, ends.get(cursor, cursor))
            tokens += count_tokens("\n" + lines[cursor - first])
            cursor += 1
        if row > start and cost + tokens > max_tokens:
            groups.append((start, row - 1))
            if len(groups) >= capacity:
                return None
            start = row
            cost = prefix_tokens
        cost += tokens
    groups.append((start, renderer.table.row_count - 1))
    if not budget.reserve(per_range * len(groups)):
        return None

    # Tokenization need not be additive. Verify before committing a split.
    plans = []
    for lo, hi in groups:
        begin = 0 if lo == first else lo
        measured = count_tokens(renderer.render(begin, hi))
        if measured > max_tokens:
            if lo != hi:
                return None
            plans.append(TableRangePlan(begin, hi, True, measured))
        else:
            plans.append(TableRangePlan(begin, hi))
    return plans


def _plan_ranges(
    renderer: TableRowRenderer, max_tokens: int, budget: RepetitionBudget | None = None,
) -> list[TableRangePlan]:
    table = renderer.table
    last_header = renderer.last_header
    body_rows = [r for r in range(table.row_count) if r > last_header]

    if not body_rows:
        return [TableRangePlan(0, table.row_count - 1)]

    # Fast path: whole table fits
    whole = renderer.render(0, table.row_count - 1)
    if count_tokens(whole) <= max_tokens:
        return [TableRangePlan(0, table.row_count - 1)]

    # Compute header cost once (header rows + separator line)
    header_md = renderer.prefix()
    header_tokens = count_tokens(header_md)
    if (table.extraction_method == ExtractionMethod.HTML_NATIVE
            and header_tokens >= max_tokens and any(c.row_span > 1 for c in table.cells)):
        return [TableRangePlan(0, table.row_count - 1)]
    if (table.extraction_method == ExtractionMethod.HTML_NATIVE
            and len(body_rows) > 1 and header_tokens < max_tokens):
        plans = _html_ranges(renderer, whole, header_md, header_tokens, max_tokens,
                             budget or RepetitionBudget())
        return plans or [TableRangePlan(0, table.row_count - 1)]
    # Planning also constructs a slice per row. Bound that work even when
    # many individually small tables occur together. Include the caption.
    cost = len(header_md) * len(body_rows)
    if len(body_rows) > 1 and (
        cost > 4 * len(whole)
        or (table.caption and header_tokens >= max_tokens)
        or not (budget or RepetitionBudget()).reserve(cost)
    ):
        return [TableRangePlan(0, table.row_count - 1)]

    # Per-body-row incremental token cost
    row_costs: dict[int, int] = {}
    for r in body_rows:
        single_slice = renderer.render(r, r)
        row_costs[r] = max(1, count_tokens(single_slice) - header_tokens)

    ranges: list[TableRangePlan] = []
    group_start = 0          # first range covers header (starts at row 0)
    group_body_rows: list[int] = []
    accumulated_body_tokens = 0

    def _flush_group() -> None:
        is_single = len(group_body_rows) == 1
        row_cost = accumulated_body_tokens  # equals row_costs[group_body_rows[0]] when single
        oversize = is_single and (header_tokens + row_cost > max_tokens) and not (
            table.caption and header_tokens >= max_tokens and row_cost <= max_tokens
        )
        estimated = header_tokens + accumulated_body_tokens if oversize else 0
        ranges.append(TableRangePlan(
            group_start,
            group_body_rows[-1],
            oversize=oversize,
            estimated_tokens=estimated,
        ))

    for row in body_rows:
        rt = row_costs[row]
        if not group_body_rows:
            # Always accept at least one body row (handles oversized single rows)
            group_body_rows.append(row)
            accumulated_body_tokens += rt
        elif header_tokens + accumulated_body_tokens + rt <= max_tokens:
            group_body_rows.append(row)
            accumulated_body_tokens += rt
        else:
            _flush_group()
            group_start = row
            group_body_rows = [row]
            accumulated_body_tokens = rt

    if group_body_rows:
        _flush_group()

    return ranges


def make_table_chunk_meta(
    block: Block,
    row_start: int,
    row_end: int,
    plan: TableRangePlan | None = None,
    chunk_budget_tokens: int = 0,
) -> dict:
    """Build Chunk.metadata for a table row-range chunk."""
    td = block.table_data
    assert td is not None

    meta: dict = {
        "content_type": "table_chunk",
        "table_id": block.checksum,
        "table_block_id": block.id,
        "row_start": row_start,
        "row_end": row_end,
        "header_rows": repeated_headers(td),
    }

    if td.extraction_method is not None:
        meta["extraction_method"] = str(td.extraction_method)

    # Source-page provenance: narrow to the pages that contributed this range
    td_meta = td.metadata or {}
    relevant_pages = _relevant_source_pages(td_meta, row_start, row_end)
    if relevant_pages is not None:
        meta["source_pages"] = relevant_pages

    # Sheet/slide provenance (XLSX, PPTX)
    blk_meta = block.metadata or {}
    for key in ("sheet", "slide"):
        if key == "sheet" and isinstance(blk_meta.get(key), str) and len(blk_meta[key]) > 31:
            meta["sheet_name_omitted"] = True
            continue
        if key in blk_meta:
            meta[key] = blk_meta[key]

    # Oversize row: single row that exceeds the token budget, emitted intact
    if plan is not None and plan.oversize:
        meta["oversize_row"] = True
        meta["estimated_tokens"] = plan.estimated_tokens
        if chunk_budget_tokens > 0:
            meta["budget_tokens"] = chunk_budget_tokens

    # Compact table-quality summary (populated by TableQualityValidator before chunking)
    tq = blk_meta.get("table_quality")
    if tq:
        meta["table_quality_status"] = tq.get("overall_status", "unknown")
        risk_names = [
            s["name"] for s in tq.get("signals", []) if s.get("status") == "risk"
        ]
        if risk_names:
            meta["table_quality_signal_names"] = risk_names

    return meta
