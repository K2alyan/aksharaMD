from __future__ import annotations

from functools import cached_property

from ..models.table import ExtractionMethod, TableData
from ..utils import escape_tag_openers, literal_line


def _caption(table: TableData) -> str:
    if table.extraction_method == ExtractionMethod.HTML_NATIVE and table.caption:
        return literal_line(table.caption) + "\n\n"
    return ""


def render_table_markdown(table: TableData) -> str:
    """Render TableData to deterministic GFM pipe-delimited Markdown.

    Policy:
    - Rows ordered by row index (ascending).
    - Columns ordered by column index (ascending).
    - Headerless HTML or a promoted XLSX label/value sheet gets a blank Markdown header.
    - Other tables use a separator after row 0.
      When header_detection='none', the semantic truth (header_rows=[]) is preserved
      in table_data; the separator is a compatibility artifact for valid GFM.
    - Pipe chars in cell text escaped as \\|.
    - Newlines in cell text replaced with space.
    - Empty cell text (text="") renders as no text between pipes (|  |).
    - Span-covered positions rendered as single-space cells (|   |) to preserve column count.
    - Missing extraction positions also rendered as single-space cells.
    """
    if table.row_count == 0 or table.column_count == 0:
        return ""

    if table.metadata.get("xlsx_label_value") or table.extraction_method == ExtractionMethod.HTML_NATIVE:
        return render_row_range(table, 0, table.row_count - 1)

    # Build display grid: (row, col) -> rendered text
    grid: dict[tuple[int, int], str] = {}
    for cell in table.cells:
        rendered = _render_cell_text(cell.text)
        grid[(cell.row, cell.column)] = rendered

    lines: list[str] = []
    for r in range(table.row_count):
        row_parts: list[str] = []
        for c in range(table.column_count):
            text = grid.get((r, c), " ")   # missing/covered -> single space
            row_parts.append(text)
        lines.append("| " + " | ".join(row_parts) + " |")
        if r == 0:
            sep_parts = ["---"] * table.column_count
            lines.append("| " + " | ".join(sep_parts) + " |")

    return _caption(table) + "\n".join(lines)


def repeated_headers(table: TableData) -> list[int]:
    """Keep legacy row-zero inference outside formats with explicit semantics."""
    if table.metadata.get("xlsx_label_value"):
        return []
    if table.extraction_method == ExtractionMethod.HTML_NATIVE:
        return sorted(table.header_rows)
    return sorted(table.header_rows) or [0]


def render_blank_header(table: TableData) -> str:
    """Structural header for label/value tables, shared with the range planner."""
    return "\n".join("| " + " | ".join([value] * table.column_count) + " |" for value in ("", "---"))


def render_row_range(table: TableData, row_start: int, row_end: int) -> str:
    """Render a row range [row_start, row_end] inclusive.

    Body-only ranges (row_start > last header row) get header rows prepended
    automatically. GFM HTML output puts its separator after the first header.
    Used by the table-aware chunker to render table sub-ranges for embedding.
    """
    return TableRowRenderer(table).render(row_start, row_end)


class TableRowRenderer:
    """Share the sparse display grid only while chunking one unchanged table."""

    def __init__(self, table: TableData) -> None:
        self.table = table
        self.header_rows = repeated_headers(table)
        self.last_header = self.header_rows[-1] if self.header_rows else -1

    def prefix(self) -> str:
        if self.header_rows:
            return self.render(0, self.last_header)
        return _caption(self.table) + render_blank_header(self.table)

    @cached_property
    def _grid(self) -> dict[tuple[int, int], str]:
        return {(cell.row, cell.column): _render_cell_text(cell.text) for cell in self.table.cells}

    def render(self, row_start: int, row_end: int) -> str:
        row_start = max(0, row_start)
        row_end = min(self.table.row_count - 1, row_end)
        width = self.table.column_count
        if row_start > row_end or not width:
            return ""

        last_header = self.last_header
        rows = list(range(row_start, row_end + 1))
        if row_start > last_header:
            rows = self.header_rows + rows

        grid = self._grid
        lines: list[str] = []
        if not self.header_rows:
            lines.append(render_blank_header(self.table))
        separator = 0 if self.header_rows and self.table.extraction_method == ExtractionMethod.HTML_NATIVE else last_header
        for r in rows:
            row_parts = [grid.get((r, c), " ") for c in range(width)]
            lines.append("| " + " | ".join(row_parts) + " |")
            if r == separator:
                lines.append("| " + " | ".join(["---"] * width) + " |")

        return _caption(self.table) + "\n".join(lines)


def _render_cell_text(text: str) -> str:
    """Prepare cell text for pipe-table rendering."""
    # Normalize newlines to space
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    # Escape pipe characters
    text = text.replace("|", r"\|")
    return escape_tag_openers(text)


def _tsv_cell_text(text: str) -> str:
    """Prepare cell text for TSV rendering: replace tabs and newlines with space."""
    text = text.replace("\t", " ")
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text


def render_table_tsv(table: TableData) -> str:
    """Tab-separated values. One row per line. Header rows first.

    Escape tabs in cell text as a space. Escape newlines as space.
    Empty cell: empty string between tabs. Missing/covered: single space.
    Preserve header rows in order.
    """
    if table.row_count == 0 or table.column_count == 0:
        return ""

    # Build display grid
    grid: dict[tuple[int, int], str] = {}
    for cell in table.cells:
        grid[(cell.row, cell.column)] = _tsv_cell_text(cell.text)

    # Determine row order: header rows first, then body rows
    header_rows_sorted = sorted(table.header_rows) if table.header_rows else []
    header_set = set(header_rows_sorted)
    body_rows = [r for r in range(table.row_count) if r not in header_set]
    row_order = header_rows_sorted + body_rows

    lines: list[str] = []
    for r in row_order:
        row_parts: list[str] = []
        for c in range(table.column_count):
            text = grid.get((r, c), " ")  # missing/covered -> single space
            row_parts.append(text)
        lines.append("\t".join(row_parts))

    return "\n".join(lines)


def render_table_row_records(table: TableData) -> str:
    """ColName=value; ColName=value format. One logical data row per line.

    Only usable with one leading header row, no spans, and column_count <= 12.
    Header names must be non-empty and unique; do not invent replacement names.
    Empty/missing cell value: (empty string after =).
    Skip header rows themselves; only emit body rows.
    Return empty string when header context or cell associations cannot be preserved.
    """
    if table.header_rows != [0] or table.column_count > 12:
        return ""
    if any(cell.row_span != 1 or cell.column_span != 1 for cell in table.cells):
        return ""
    if table.row_count == 0 or table.column_count == 0:
        return ""

    # Build display grid
    grid: dict[tuple[int, int], str] = {}
    for cell in table.cells:
        grid[(cell.row, cell.column)] = _tsv_cell_text(cell.text)

    # Collect header names from the last header row
    last_header_row = max(table.header_rows)
    raw_names: list[str] = []
    for c in range(table.column_count):
        raw_names.append(grid.get((last_header_row, c), "").strip())

    # Ambiguous keys cannot preserve column identity in record form.
    if not all(raw_names) or len(set(raw_names)) != len(raw_names):
        return ""
    col_names = raw_names

    # Determine body rows (exclude all header rows)
    header_set = set(table.header_rows)
    body_rows = [r for r in range(table.row_count) if r not in header_set]

    if not body_rows:
        return ""

    lines: list[str] = []
    for r in body_rows:
        parts: list[str] = []
        for c in range(table.column_count):
            val = grid.get((r, c), "")
            if val == " ":  # missing/covered cell
                val = ""
            parts.append(f"{col_names[c]}={val}")
        lines.append("; ".join(parts))

    return "\n".join(lines)


def render_table_preview_reference(
    table: TableData,
    table_id: str,
    artifact_path: str | None,
    preview_rows: int = 5,
    title: str | None = None,
) -> str:
    """Preview + artifact reference.

    Format:
      Table: <title or 'Untitled'>
      Rows: <row_count - len(header_rows)>
      Columns: <comma-separated header names or Col1,Col2,...>

      <TSV preview of first preview_rows body rows (tab-separated, no trailing tab)>

      [<omitted_count> additional rows omitted. Full structured table: <artifact_path or 'unavailable'>]

    If all body rows fit in preview_rows, omit the final bracketed line.
    If artifact_path is None: use 'unavailable' in the bracket.
    """
    if table.row_count == 0 or table.column_count == 0:
        return f"[Table {table_id}: empty]"

    header_count = len(table.header_rows) if table.header_rows else 0
    body_row_count = max(0, table.row_count - header_count)
    ap = artifact_path or "unavailable"
    display_title = title or "Untitled"

    # Build grid
    grid: dict[tuple[int, int], str] = {}
    for cell in table.cells:
        grid[(cell.row, cell.column)] = _tsv_cell_text(cell.text)

    # Column names
    header_rows_sorted = sorted(table.header_rows) if table.header_rows else []
    if header_rows_sorted:
        last_header_row = max(header_rows_sorted)
        col_names = [grid.get((last_header_row, c), f"Col{c + 1}").strip() or f"Col{c + 1}"
                     for c in range(table.column_count)]
    else:
        col_names = [f"Col{c + 1}" for c in range(table.column_count)]

    header_set = set(table.header_rows)
    body_rows = [r for r in range(table.row_count) if r not in header_set]
    preview_body = body_rows[:preview_rows]
    omitted_count = max(0, len(body_rows) - preview_rows)

    lines: list[str] = [
        f"Table: {display_title}",
        f"Rows: {body_row_count}",
        f"Columns: {', '.join(col_names)}",
        "",
    ]

    # Keep upper header context (including units) even in a short preview.
    if len(header_rows_sorted) > 1:
        for r in header_rows_sorted:
            lines.append("\t".join(grid.get((r, c), " ") for c in range(table.column_count)))
        lines.append("")

    for r in preview_body:
        row_parts = [grid.get((r, c), " ") for c in range(table.column_count)]
        lines.append("\t".join(row_parts))

    if omitted_count > 0:
        lines.append("")
        lines.append(f"[{omitted_count} additional rows omitted. Full structured table: {ap}]")

    return "\n".join(lines)


def render_table_json_reference(
    table: TableData,
    table_id: str,
    artifact_path: str | None,
) -> str:
    """Compact reference only. No inline data.

    Format: [Table <table_id>: <body_row_count> rows x <column_count> columns. Full data: <artifact_path or 'unavailable'>]
    """
    header_count = len(table.header_rows) if table.header_rows else 0
    body_row_count = max(0, table.row_count - header_count)
    ap = artifact_path or "unavailable"
    return f"[Table {table_id}: {body_row_count} rows x {table.column_count} columns. Full data: {ap}]"
