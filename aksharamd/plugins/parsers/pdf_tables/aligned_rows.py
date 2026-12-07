"""Reconstruct a ruled table whose native text lines are individual cells."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

import pymupdf

from ....models.table import BoundingBox, ExtractionMethod, TableCell, TableData

_ROW_TOLERANCE = 1.0  # PDF points
_MIN_GUTTER = 2.0
_LIGATURES = str.maketrans(dict(zip("ﬀﬁﬂﬃﬄﬅﬆ", ("ff", "fi", "fl", "ffi", "ffl", "st", "st"))))
_SUPERSCRIPTS = str.maketrans("0123456789+-=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾")
_SUPER_CHARS = frozenset("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾")
_FILLED_OR_STROKED = (1 << 3) | (1 << 4)


@dataclass(frozen=True)
class _CellLine:
    text: str
    bbox: pymupdf.Rect
    baseline: float


def _cell_text(spans: list[dict]) -> str | None:
    parts = []
    for span in spans:
        text = span["text"].translate(_LIGATURES)
        if span["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT:
            text = text.translate(_SUPERSCRIPTS)
            if any(char not in _SUPER_CHARS and not char.isspace() for char in text):
                return None
        parts.append(text)
    text = " ".join("".join(parts).split())
    return text if text and "\ufffd" not in text else None


def _table_lines(page: pymupdf.Page, area: pymupdf.Rect) -> list[_CellLine] | None:
    # Clip by source line after extraction, since a PyMuPDF character clip
    # can silently return only the in-bounds part of an overlong cell.
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    lines = []
    missing_visibility_flags = False
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            bbox = pymupdf.Rect(line["bbox"])
            if not bbox.intersects(area):
                continue
            spans = line["spans"]
            regular = next(
                (
                    span for span in spans
                    if span["text"].strip() and not span["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT
                ),
                None,
            )
            if regular is None:
                return None
            baseline = regular["origin"][1]
            if not area.y0 < baseline < area.y1:
                continue  # A caption may have descenders below the top rule.
            if not area.contains(bbox) or line["dir"] != (1.0, 0.0):
                return None
            for span in spans:
                char_flags = span.get("char_flags")
                if span.get("alpha") == 0 or (
                    char_flags is not None and not char_flags & _FILLED_OR_STROKED
                ):
                    return None
                missing_visibility_flags |= char_flags is None
            text = _cell_text(spans)
            if text is None:
                return None
            lines.append(_CellLine(text, bbox, baseline))
    if missing_visibility_flags and any(
        (span["type"] == 3 or span.get("opacity") == 0)
        and pymupdf.Rect(span["bbox"]).intersects(area)
        for span in page.get_texttrace()
    ):
        return None
    return lines


def _group_rows(lines: list[_CellLine]) -> list[list[_CellLine]]:
    rows: list[list[_CellLine]] = []
    for cell in sorted(lines, key=lambda cell: cell.baseline):
        if not rows or cell.baseline - rows[-1][0].baseline > _ROW_TOLERANCE:
            rows.append([])
        rows[-1].append(cell)
    return [sorted(row, key=lambda cell: cell.bbox.x0) for row in rows]


def _pdf_bbox(rect: pymupdf.Rect) -> BoundingBox:
    return BoundingBox(
        x0=rect.x0, y0=rect.y0, x1=rect.x1, y1=rect.y1, coordinate_space="pdf_points",
    )


def extract_aligned_rows(
    page: pymupdf.Page,
    bbox: tuple[float, float, float, float],
    header_bottom: float,
    page_num: int,
) -> TableData | None:
    """Recover a single header and a complete aligned body inside caller-verified rules."""
    area = pymupdf.Rect(bbox)
    if area.is_empty or not area.y0 < header_bottom < area.y1:
        return None
    lines = _table_lines(page, area)
    if lines is None:
        return None
    rows = _group_rows(lines)
    if len(rows) < 3 or not 2 <= len(rows[0]) <= 12:
        return None
    header, *body = rows
    if any(cell.bbox.y1 > header_bottom for cell in header):
        return None
    if any(cell.bbox.y0 < header_bottom for row in body for cell in row):
        return None

    gutters = []
    for left, right in zip(header, header[1:]):
        if right.bbox.x0 - left.bbox.x1 < _MIN_GUTTER:
            return None
        gutters.append((left.bbox.x1 + right.bbox.x0) / 2)
    width = len(header)
    for row in body:
        if len(row) != width or any(
            bisect_right(gutters, (cell.bbox.x0 + cell.bbox.x1) / 2) != column
            for column, cell in enumerate(row)
        ):
            return None
    for column in range(width - 1):
        right_edge = max(row[column].bbox.x1 for row in rows)
        left_edge = min(row[column + 1].bbox.x0 for row in rows)
        if left_edge - right_edge < _MIN_GUTTER:
            return None

    return TableData(
        row_count=len(rows),
        column_count=width,
        cells=[
            TableCell(text=cell.text, row=row_num, column=column, bbox=_pdf_bbox(cell.bbox))
            for row_num, row in enumerate(rows)
            for column, cell in enumerate(row)
        ],
        header_rows=[0],
        header_detection="inferred",
        bbox=_pdf_bbox(area),
        page=page_num,
        extraction_method=ExtractionMethod.PDF_BOOKTABS,
        metadata={"source": "hrule"},
    )
