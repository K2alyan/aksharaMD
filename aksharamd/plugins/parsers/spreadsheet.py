from __future__ import annotations

import csv as _csv
import io
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from pydantic import ValidationError

from ...context import CompilationContext
from ...models.block import Block, BlockType, ExtractionConfidence
from ...models.document import Document
from ...models.table import ExtractionMethod, TableCell, TableData
from ..base import ParserPlugin
from ..registry import register_parser

if TYPE_CHECKING:
    from ...models.key_value import KeyValueGroup

_MAX_ROWS_PER_SHEET = 500
_MAX_COLS = 20
_XLSX_LARGE_FILE_BYTES = 10 * 1024 * 1024
_CELL_TEXT_MAX = 80
_MAX_FORMAT_CHARS = 254


def _trunc(s: str) -> str:
    s = " ".join(str(s).splitlines()).strip()
    return s[:_CELL_TEXT_MAX] + "…" if len(s) > _CELL_TEXT_MAX else s


def _build_merged_ranges(ws) -> tuple[dict[tuple[int, int], tuple[int, int]], set[tuple[int, int]]]:
    """Return (masters, slaves) where:
    masters: {(r0,c0): (row_span, col_span)} — 0-indexed master positions
    slaves: set of (r,c) — 0-indexed slave positions to skip
    """
    masters: dict[tuple[int, int], tuple[int, int]] = {}
    slaves: set[tuple[int, int]] = set()
    for rng in ws.merged_cells.ranges:
        anchor = rng.min_row - 1, rng.min_col - 1
        if anchor[0] >= _MAX_ROWS_PER_SHEET + 1 or anchor[1] >= _MAX_COLS:
            continue
        # Validate every covered preview slot, including anchors. An anchor
        # hidden by another range would otherwise disappear before validation.
        for row in range(anchor[0], min(rng.max_row, _MAX_ROWS_PER_SHEET + 1)):
            for col in range(anchor[1], min(rng.max_col, _MAX_COLS)):
                slot = row, col
                if slot in masters or slot in slaves:
                    raise ValueError("Overlapping worksheet merges")
                if slot == anchor:
                    masters[slot] = (rng.max_row - row, rng.max_col - col)
                else:
                    slaves.add(slot)
    return masters, slaves


_KV_HEADER_NAMES = frozenset({
    "name", "value", "key", "field", "property", "attribute",
    "id", "score", "count", "total", "amount", "date", "type",
    "category", "description", "label", "item", "col1", "col2",
})


def _is_kv_region(cells: list, row_count: int, col_count: int) -> bool:
    """Return True if this region looks like a 2-column KV layout, not a data table.

    Criteria:
    - Exactly 2 columns populated
    - Short region (<= 20 rows) — data tables tend to be taller
    - First column: all short text (labels, <= 6 words)
    - Second column: all short values (<= 80 chars)
    - At least 3 rows
    - No repeated first-column values (otherwise it's a data table)
    - First row must not look like a column-header pair (e.g., "Name"/"Value",
      "ID"/"Score" — conventional header names are rejected)
    """
    if col_count != 2:
        return False
    if row_count < 3:
        return False
    # KV layouts are compact; large tables are data tables
    if row_count > 20:
        return False

    # Check if the first row looks like a column-header pair
    first_row: dict[int, str] = {}
    for cell in cells:
        if cell.row == 0:
            first_row[cell.column] = cell.text.strip().lower()

    first_col0 = first_row.get(0, "")
    first_col1 = first_row.get(1, "")
    # If either of the first-row values are generic column header names, it's a data table
    if first_col0 in _KV_HEADER_NAMES or first_col1 in _KV_HEADER_NAMES:
        return False

    col0_values: dict[str, bool] = {}
    for cell in cells:
        if cell.column == 0:
            text = cell.text.strip()
            if not text:
                continue
            # Long labels are likely column headers or prose, not KV labels
            if len(text.split()) > 6:
                return False
            # Repeated first-column values → data table
            if text in col0_values:
                return False
            col0_values[text] = True
        elif cell.column == 1:
            if len(cell.text) > 80:
                return False

    # Must have at least 3 matching key-value pairs
    return len(col0_values) >= 3


def _xlsx_cells_to_kv_group(cells: list, sheet_name: str) -> KeyValueGroup | None:
    """Convert a two-column cell list to a KeyValueGroup."""
    from ...models.key_value import KeyValueEntry, KeyValueGroup, KeyValueGroupType

    # Build row -> (col0_text, col1_text) map
    row_map: dict[int, dict[int, str]] = {}
    for cell in cells:
        row_map.setdefault(cell.row, {})[cell.column] = cell.text.strip()

    entries = []
    for r in sorted(row_map.keys()):
        row = row_map[r]
        key = row.get(0, "").strip()
        value = row.get(1, "").strip()
        if value and not key:
            # Retain the table and source coordinates instead of dropping an unlabelled value.
            return None
        if key:
            entries.append(KeyValueEntry(
                key=key,
                value=value,
                confidence="extracted",
            ))

    if len(entries) < 3:
        return None

    return KeyValueGroup(
        entries=entries,
        title=sheet_name,
        group_type=KeyValueGroupType.METADATA,
        extraction_method="xlsx.two_column_region",
        confidence="extracted",
    )


# ── XLSX ──────────────────────────────────────────────────────────────────────

def _check_table_formats(cells: list[TableCell], reference) -> bool:
    """Keep only codes confirmed at the same source coordinate."""
    pending = {(c.row, c.column): c for c in cells if c.number_format}
    if reference is not None and pending:
        try:
            height = max(r for r, _ in pending) + 1
            width = max(c for _, c in pending) + 1
            for row in reference.iter_rows(max_row=height, max_col=width):
                for item in row:
                    # Ordinary cells lose the original style index. Negative
                    # indices can otherwise select an unrelated style.
                    if getattr(item, "_style_id", -1) < 0:
                        continue
                    key = (item.row - 1, item.column - 1)
                    if key in pending and pending[key].number_format == item.number_format:
                        del pending[key]
        except Exception:
            # A truncated or malformed reference leaves remaining codes unverified.
            pass
    for cell in pending.values():
        cell.number_format = None
    return not pending


class XlsxParser(ParserPlugin):
    name = "xlsx_parser"
    supported_types = ["xlsx", "xlsm", "xltx", "xltm"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        with ExitStack() as handles:
            try:
                return self._read_workbook(ctx, handles)
            except ValidationError:
                # Model exceptions carry the original inputs in errors().
                ctx.error("XLSX_PARSE_ERROR", "Workbook data could not be validated.")
                return ctx

    def _read_workbook(self, ctx: CompilationContext, handles: ExitStack) -> CompilationContext:
        import openpyxl
        from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

        path = Path(ctx.source)
        # All ordinary views must refer to identical bytes. With no
        # compiler snapshot, probe one bounded stream and rewind it for
        # large files rather than allocating a second full-size buffer.
        try:
            stream: BinaryIO
            snapshot = ctx.raw_source_bytes
            if snapshot is None:
                stream = handles.enter_context(path.open("rb"))
                snapshot = stream.read(_XLSX_LARGE_FILE_BYTES + 1)
                stream.seek(0)
            else:
                stream = handles.enter_context(io.BytesIO(snapshot))
            read_only = len(snapshot) > _XLSX_LARGE_FILE_BYTES
            primary = stream if read_only else handles.enter_context(io.BytesIO(snapshot))
            wb = openpyxl.load_workbook(primary, read_only=read_only, data_only=True)
        except Exception:
            ctx.error("XLSX_PARSE_ERROR", "Workbook could not be opened.")
            return ctx

        handles.callback(wb.close)
        # Secondary load for formulas (non-read-only small files only)
        wb_f = None
        if not read_only:
            try:
                wb_f = openpyxl.load_workbook(handles.enter_context(io.BytesIO(snapshot)), read_only=False, data_only=False)
                handles.callback(wb_f.close)
            except Exception:
                wb_f = None
        else:
            ctx.warn(
                code="W_XLSX_STREAMING_LIMIT",
                message=(
                    "Streaming mode skips formula expressions, number formats and merged ranges. "
                    "Cells with no cached formula result may appear blank."
                ),
                source=str(path),
                metadata={"parser": self.name, "warning_maturity": "candidate"},
            )

        blocks: list[Block] = []
        idx = 0

        style_book = None
        style_open_failed = False
        for sheet_number, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            if not hasattr(ws, "iter_rows"):
                ctx.warn(
                    code="W_XLSX_CHART_SHEET",
                    message=f"Sheet {sheet_number} is not a worksheet. Its chart content was skipped.",
                    source=str(path),
                    metadata={"parser": self.name, "sheet_number": sheet_number, "warning_maturity": "candidate"},
                )
                continue
            ws_f = wb_f[sheet_name] if wb_f is not None else None

            blocks.append(Block(type=BlockType.HEADING, content=sheet_name, level=2, index=idx))
            idx += 1

            try:
                masters, slaves = _build_merged_ranges(ws) if not read_only else ({}, set())
            except (ValueError, AttributeError, TypeError):
                ctx.error("XLSX_PARSE_ERROR", f"Sheet {sheet_number} has invalid merged ranges.")
                return ctx

            cells: list[TableCell] = []
            col_count = 0
            rows_added = 0
            clipped_merges = 0
            clipped_cells = 0
            formulas_without_values = 0
            data_tables = 0
            format_read_failed = not read_only and ws_f is None
            extent_uncertain = False
            beyond_preview = False
            formula_read_failed = not read_only and ws_f is None

            # Normal worksheets materialize missing cells through max_row.
            # Capture dimensions before iteration so the cap cannot grow the sheet.
            worksheet_rows = ws.max_row
            worksheet_columns = ws.max_column
            row_limit = _MAX_ROWS_PER_SHEET + 1
            if not read_only and worksheet_rows is not None:
                row_limit = min(row_limit, worksheet_rows)
            col_limit = min(worksheet_columns, _MAX_COLS) if worksheet_columns else None
            if read_only:
                # Streaming dimensions are producer hints. Probe the bounded
                # window once so a stale narrow dimension cannot erase cells.
                try:
                    window = list(ws.iter_rows(max_row=row_limit + 1, max_col=_MAX_COLS))
                except Exception:
                    ctx.error("XLSX_PARSE_ERROR", f"Sheet {sheet_number} could not be read.")
                    return ctx
                # Look ahead without exporting the probe row or widening the grid.
                if len(window) > row_limit:
                    beyond_preview = any(item.value is not None for item in window.pop())
                observed = 0
                last_value_row = 0
                for number, values in enumerate(window, 1):
                    for column, item in enumerate(values, 1):
                        if item.value is not None:
                            observed = max(observed, column)
                            last_value_row = number
                missing = worksheet_rows is None or worksheet_columns is None
                extent_uncertain = (
                    missing or last_value_row > (worksheet_rows or 0) or observed > (worksheet_columns or 0)
                    or (beyond_preview and (worksheet_rows or 0) <= row_limit)
                )
                if extent_uncertain:
                    ctx.warn(
                        code="W_XLSX_DIMENSION_UNCERTAIN",
                        message=(
                            f"Sheet {sheet_number} has missing or understated dimensions. "
                            "The preview cannot establish the full sheet extent."
                        ),
                        source=str(path),
                        metadata={
                            "parser": self.name,
                            "sheet_number": sheet_number,
                            "reason": "missing" if missing else "understated",
                            "warning_maturity": "candidate",
                        },
                    )
                width = max(col_limit or 0, observed)
                preview_rows = (row[:width] for row in window)
            else:
                preview_rows = ws.iter_rows(max_row=row_limit, max_col=col_limit)
            for r_idx, row in enumerate(preview_rows):
                for c_idx, cell in enumerate(row):
                    if c_idx >= _MAX_COLS:
                        break
                    if (r_idx, c_idx) in slaves:
                        continue

                    row_span, col_span = masters.get((r_idx, c_idx), (1, 1))

                    cell_metadata: dict[str, object] = {}
                    if r_idx + row_span > row_limit or c_idx + col_span > _MAX_COLS:
                        cell_metadata = {"source_row_span": row_span, "source_column_span": col_span}
                        row_span = min(row_span, row_limit - r_idx)
                        col_span = min(col_span, _MAX_COLS - c_idx)
                        clipped_merges += 1

                    # Get cached display value
                    raw_val = cell.value
                    formula = None
                    data_type = None
                    number_format = None

                    if ws_f is not None:
                        try:
                            fc = ws_f.cell(r_idx + 1, c_idx + 1)
                            data_type = fc.data_type
                            if fc.data_type == 'f':
                                value = fc.value
                                if isinstance(value, (ArrayFormula, DataTableFormula)):
                                    # Only the anchor carries the range definition.
                                    cell_metadata.update(formula_kind=value.t, formula_range=value.ref)
                                if isinstance(value, DataTableFormula):
                                    data_tables += 1
                                else:
                                    expression = value.text if isinstance(value, ArrayFormula) else value
                                    # openpyxl can return just "=" for an empty formula tag.
                                    if isinstance(expression, str) and expression.strip() not in ("", "="):
                                        formula = expression
                                    else:
                                        formula_read_failed = True
                        except Exception:
                            # Formula-workbook cell access can fail sporadically
                            # (openpyxl raises on some malformed formulas / merged
                            # cell shadows).  Fall back to the display-only value
                            # rather than aborting the whole sheet parse.
                            formula_read_failed = True
                            format_read_failed = True
                        else:
                            try:
                                nf = fc.number_format
                                if nf and nf != 'General':
                                    if len(nf) <= _MAX_FORMAT_CHARS:
                                        number_format = nf
                                    else:
                                        format_read_failed = True
                            except Exception:
                                format_read_failed = True

                    if raw_val is not None:
                        display = _trunc(str(raw_val))
                        if len(display) > _CELL_TEXT_MAX:
                            clipped_cells += 1
                    elif formula:
                        formulas_without_values += 1
                        display = _trunc(formula)
                        if len(display) > _CELL_TEXT_MAX:
                            clipped_cells += 1
                    else:
                        display = ""

                    col_count = max(col_count, c_idx + col_span)
                    cells.append(TableCell(
                        text=display,
                        row=r_idx,
                        column=c_idx,
                        row_span=row_span,
                        column_span=col_span,
                        raw_value=raw_val,
                        formula=formula,
                        data_type=data_type or (cell.data_type if hasattr(cell, 'data_type') else None),
                        number_format=number_format,
                        metadata=cell_metadata,
                    ))
                rows_added = r_idx + 1

            if formula_read_failed:
                ctx.warn(
                    code="W_XLSX_FORMULA_UNAVAILABLE",
                    message=f"Sheet {sheet_number} could not be fully checked for formula expressions.",
                    source=str(path),
                    metadata={"parser": self.name, "sheet_number": sheet_number, "warning_maturity": "candidate"},
                )
            if data_tables:
                ctx.warn(
                    code="W_XLSX_FORMULA_DATA_TABLE",
                    message=(
                        f"Sheet {sheet_number} contains Excel data table definitions without "
                        "formula text. Only cached results, when available, are shown."
                    ),
                    source=str(path),
                    metadata={
                        "parser": self.name,
                        "sheet_number": sheet_number,
                        "data_table_count": data_tables,
                        "warning_maturity": "candidate",
                    },
                )
            if formulas_without_values:
                ctx.warn(
                    code="W_XLSX_FORMULA_NO_VALUE",
                    message=(
                        f"Sheet {sheet_number} shows formula text for {formulas_without_values} preview "
                        "cells without a readable cached value. No result was calculated."
                    ),
                    source=str(path),
                    metadata={
                        "parser": self.name,
                        "sheet_number": sheet_number,
                        "formula_count": formulas_without_values,
                        "warning_maturity": "candidate",
                    },
                )

            if clipped_cells:
                ctx.warn(
                    code="W_XLSX_CELL_LIMIT",
                    message=(
                        f"Sheet {sheet_number} clipped {clipped_cells} cell displays "
                        f"at {_CELL_TEXT_MAX} characters in the preview."
                    ),
                    source=str(path),
                    metadata={
                        "parser": self.name,
                        "sheet_number": sheet_number,
                        "clipped_cell_count": clipped_cells,
                        "character_limit": _CELL_TEXT_MAX,
                        "warning_maturity": "candidate",
                    },
                )

            # Report extents before key-value conversion can exit the sheet early.
            limits: dict[str, int] = {}
            if worksheet_rows and worksheet_rows > _MAX_ROWS_PER_SHEET + 1:
                limits.update(worksheet_rows=worksheet_rows, row_limit=_MAX_ROWS_PER_SHEET + 1)
            elif beyond_preview:
                limits["row_limit"] = row_limit
            if worksheet_columns and worksheet_columns > _MAX_COLS:
                limits.update(worksheet_columns=worksheet_columns, column_limit=_MAX_COLS)
            if clipped_merges:
                limits["clipped_merge_count"] = clipped_merges
            if limits:
                ctx.warn(
                    code="W_XLSX_PREVIEW_LIMIT",
                    message=(
                        f"Sheet {sheet_number} extends beyond the workbook preview. "
                        "Check the source for additional values."
                    ),
                    source=str(path),
                    metadata={
                        "parser": self.name,
                        "sheet_number": sheet_number,
                        "warning_maturity": "candidate",
                        **limits,
                    },
                )

            # openpyxl may synthesize A1 even for a pristine worksheet.
            # Keep the sheet heading and any evidence-bearing blank cells.
            if not cells and (extent_uncertain or limits):
                blocks.append(Block(
                    type=BlockType.PARAGRAPH,
                    content="*(No values in the preview. The full sheet extent is unverified.)*",
                    index=idx,
                ))
                idx += 1
            if not cells or (not read_only and not limits and not formula_read_failed and not format_read_failed
                             and len(cells) == 1 and cells[0].raw_value is None
                             and cells[0].data_type == "n" and not cells[0].number_format
                             and not masters):
                continue

            # Count populated rows (rows with at least one non-empty cell)
            populated_rows: set[int] = {c.row for c in cells if c.text.strip()}
            populated_row_count = len(populated_rows)

            # Check for two-column key-value layout
            # A key/value entry cannot carry a formula or its range definition.
            label_value = not clipped_merges and _is_kv_region(cells, populated_row_count, col_count)
            kv_group = None
            if label_value and not masters and not any(cell.data_type == "f" for cell in cells):
                kv_group = _xlsx_cells_to_kv_group(cells, sheet_name)
            if kv_group is not None and any(c.number_format for c in cells):
                ctx.warn(
                    code="W_XLSX_COMPACT_FORMAT",
                    message=f"Sheet {sheet_number} uses compact values without display formats. "
                            "Units or scaling present only in formats may be absent.",
                    source=str(path),
                    metadata={"parser": self.name, "sheet_number": sheet_number, "warning_maturity": "candidate"},
                )
            if kv_group is None and not read_only and any(c.number_format for c in cells):
                if style_book is None and not style_open_failed:
                    try:
                        style_book = openpyxl.load_workbook(
                            handles.enter_context(io.BytesIO(snapshot)), read_only=True, data_only=True,
                        )
                        handles.callback(style_book.close)
                    except Exception:
                        style_open_failed = True
                reference = style_book[sheet_name] if style_book and sheet_name in style_book.sheetnames else None
                if not _check_table_formats(cells, reference):
                    format_read_failed = True
                if any(c.number_format for c in cells):
                    ctx.warn(
                        code="W_XLSX_TABLE_FORMAT",
                        message=f"Sheet {sheet_number} renders raw values without display formats. "
                                "Units or scaling present only in formats may be absent.",
                        source=str(path),
                        metadata={"parser": self.name, "sheet_number": sheet_number, "warning_maturity": "candidate"},
                    )
            if format_read_failed:
                ctx.warn(
                    code="W_XLSX_NUMBER_FORMAT_UNAVAILABLE",
                    message=f"Sheet {sheet_number} has unverified number formats that were omitted.",
                    source=str(path),
                    metadata={"parser": self.name, "sheet_number": sheet_number, "warning_maturity": "candidate"},
                )

            # Omitted row count from worksheet metadata
            actual_max = worksheet_rows or rows_added
            omitted = max(0, actual_max - rows_added)

            if kv_group is not None:
                kv_block = Block.from_key_value_group(
                    kv_group,
                    page=None,
                    index=idx,
                    confidence=ExtractionConfidence.EXTRACTED,
                )
                blocks.append(kv_block)
                idx += 1
            else:
                table = TableData(
                    row_count=rows_added,
                    column_count=col_count or 1,
                    cells=cells,
                    header_rows=[] if label_value else [0],
                    header_detection="none" if label_value else "assumed_first_row",
                    span_detection="native" if not read_only else "unsupported",
                    extraction_method=ExtractionMethod.XLSX_NATIVE,
                    sheet=sheet_name,
                    metadata={
                        "omitted_rows": None if extent_uncertain else omitted,
                        **({"omitted_rows_basis": "unknown" if extent_uncertain else "declared"} if read_only else {}),
                        **({"xlsx_label_value": True} if label_value else {}),
                        "read_only_mode": read_only,
                        **({"formula_available": wb_f is not None} if not read_only else {}),
                    },
                )
                blocks.append(Block.from_table(table, index=idx, metadata={"sheet": sheet_name}))
                idx += 1

            if omitted > 0 or beyond_preview:
                notice = ("Additional rows may be omitted; the exact extent is unverified."
                          if read_only else f"{omitted} additional rows omitted")
                blocks.append(Block(
                    type=BlockType.PARAGRAPH,
                    content=f"*({notice})*",
                    index=idx,
                ))
                idx += 1

        ctx.document = Document(
            source=str(path),
            file_type=Path(path).suffix.lstrip(".").lower(),
            title=path.stem,
            pages=len(wb.sheetnames),
            blocks=blocks,
            metadata={"sheets": list(wb.sheetnames)},
        ).compute_id()
        return ctx


# ── XLS (legacy) ──────────────────────────────────────────────────────────────

class XlsParser(ParserPlugin):
    name = "xls_parser"
    supported_types = ["xls"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        import xlrd

        path = Path(ctx.source)
        try:
            wb = xlrd.open_workbook(str(path))
        except Exception:
            ctx.error("XLS_PARSE_ERROR", "Legacy workbook could not be read.")
            return ctx

        blocks: list[Block] = []
        idx = 0

        for sheet in wb.sheets():
            blocks.append(Block(type=BlockType.HEADING, content=sheet.name, level=2, index=idx))
            idx += 1
            if sheet.nrows == 0:
                continue

            ncols = min(sheet.ncols, _MAX_COLS)
            nrows = min(sheet.nrows, _MAX_ROWS_PER_SHEET + 1)

            cells: list[TableCell] = []
            for r_idx in range(nrows):
                for c_idx in range(ncols):
                    val = sheet.cell_value(r_idx, c_idx)
                    cells.append(TableCell(
                        text=_trunc(str(val)) if val is not None and val != '' else "",
                        row=r_idx,
                        column=c_idx,
                        raw_value=val,
                    ))

            omitted = max(0, sheet.nrows - nrows)
            table = TableData(
                row_count=nrows,
                column_count=ncols,
                cells=cells,
                header_rows=[0] if nrows > 0 else [],
                header_detection="assumed_first_row",
                span_detection="unsupported",
                extraction_method=ExtractionMethod.XLS_NATIVE,
                sheet=sheet.name,
                metadata={"omitted_rows": omitted},
            )
            blocks.append(Block.from_table(table, index=idx, metadata={"sheet": sheet.name}))
            idx += 1

            if omitted > 0:
                blocks.append(Block(
                    type=BlockType.PARAGRAPH,
                    content=f"*({omitted} additional rows omitted)*",
                    index=idx,
                ))
                idx += 1

        ctx.document = Document(
            source=str(path),
            file_type="xls",
            title=path.stem,
            pages=wb.nsheets,
            blocks=blocks,
            metadata={"sheets": wb.sheet_names()},
        ).compute_id()
        return ctx


# ── CSV ───────────────────────────────────────────────────────────────────────

class CsvParser(ParserPlugin):
    name = "csv_parser"
    supported_types = ["csv", "tsv"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        import chardet

        path = Path(ctx.source)
        raw = path.read_bytes()
        enc = chardet.detect(raw).get("encoding") or "utf-8"

        ext = path.suffix.lstrip(".").lower()
        delimiter = "\t" if ext == "tsv" else ","

        try:
            text = raw.decode(enc, errors="replace")
            reader = _csv.reader(io.StringIO(text), delimiter=delimiter)
            preview: list[list[str]] = []
            omitted = 0
            for record in reader:
                if not any(c.strip() for c in record):
                    continue
                if len(preview) < _MAX_ROWS_PER_SHEET + 1:
                    preview.append(record)
                else:
                    omitted += 1
        except Exception:
            ctx.error("CSV_PARSE_ERROR", "Delimited text could not be read.")
            return ctx

        if not preview:
            ctx.document = Document(source=str(path), file_type=ext, title=path.stem, blocks=[]).compute_id()
            return ctx

        nrows = len(preview)
        ncols = min(max(len(r) for r in preview), _MAX_COLS)

        cells: list[TableCell] = []
        affected_rows = 0
        omitted_fields = 0
        clipped_cells = 0
        for r_idx, row in enumerate(preview):
            if len(row) > ncols:
                affected_rows += 1
                omitted_fields += len(row) - ncols
            for c_idx in range(ncols):
                val = row[c_idx] if c_idx < len(row) else ""
                display = _trunc(val)
                # Only clipped values carry an extra character beyond the limit (the ellipsis).
                if len(display) > _CELL_TEXT_MAX:
                    clipped_cells += 1
                cells.append(TableCell(
                    text=display,
                    row=r_idx,
                    column=c_idx,
                ))

        if affected_rows:
            ctx.warn(
                code="W_CSV_COLUMN_LIMIT",
                message=(
                    f"Delimited preview omitted {omitted_fields} fields beyond column {_MAX_COLS} "
                    f"across {affected_rows} preview rows."
                ),
                source=str(path),
                metadata={
                    "parser": self.name,
                    "column_limit": _MAX_COLS,
                    "affected_row_count": affected_rows,
                    "omitted_field_count": omitted_fields,
                    "warning_maturity": "candidate",
                },
            )

        if clipped_cells:
            ctx.warn(
                code="W_CSV_CELL_LIMIT",
                message=f"Delimited preview clipped {clipped_cells} cell values at {_CELL_TEXT_MAX} characters.",
                source=str(path),
                metadata={
                    "parser": self.name,
                    "character_limit": _CELL_TEXT_MAX,
                    "clipped_cell_count": clipped_cells,
                    "warning_maturity": "candidate",
                },
            )

        if omitted:
            ctx.warn(
                code="W_CSV_ROW_LIMIT",
                message=f"Delimited preview omitted {omitted} nonblank records after the first {nrows}.",
                source=str(path),
                metadata={
                    "parser": self.name,
                    "row_limit": nrows,
                    "omitted_row_count": omitted,
                    "warning_maturity": "candidate",
                },
            )

        method = ExtractionMethod.TSV_NATIVE if ext == "tsv" else ExtractionMethod.CSV_NATIVE

        table = TableData(
            row_count=nrows,
            column_count=ncols,
            cells=cells,
            header_rows=[0] if nrows > 0 else [],
            header_detection="assumed_first_row",
            span_detection="unsupported",
            extraction_method=method,
            metadata={"omitted_rows": omitted},
        )

        blocks: list[Block] = [
            Block(type=BlockType.METADATA,
                  content=f"File: {path.name} | Columns: {ncols} | Rows: {nrows + omitted - 1}",
                  index=0),
            Block.from_table(table, index=1),
        ]
        if omitted > 0:
            blocks.append(Block(type=BlockType.PARAGRAPH,
                                content=f"*({omitted} additional rows omitted from preview)*",
                                index=2))

        ctx.document = Document(
            source=str(path),
            file_type=ext,
            title=path.stem,
            pages=1,
            blocks=blocks,
            metadata={"columns": ncols, "rows": nrows + omitted - 1},
        ).compute_id()
        return ctx


register_parser("xlsx", XlsxParser)
register_parser("xlsm", XlsxParser)
register_parser("xls",  XlsParser)
register_parser("csv",  CsvParser)
register_parser("tsv",  CsvParser)
