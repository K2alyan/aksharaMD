"""Source-authored content and positions, independent of parser output."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass(frozen=True)
class TextLine:
    page: int
    text: str
    y: int
    size: int = 11
    level: int | None = None


@dataclass(frozen=True)
class SourceTable:
    page: int
    caption: str
    top: int
    rows: tuple[tuple[str, ...], ...]


TEXT_LINES = (
    TextLine(1, "Regional Operations Report", 70, 24, level=1),
    TextLine(1, "Reporting Scope", 114, 18, level=2),
    TextLine(1, "The figures cover completed operations only.", 142),
    TextLine(1, "Open claims are excluded from this report.", 164),
    TextLine(2, "Review Notes", 278, 18, level=2),
    TextLine(2, "Final totals exclude pending adjustments.", 306),
    TextLine(2, "The review period ends on 31 December 2025.", 328),
)
HEADERS = ("Metric", "2024", "2025", "Unit")
TABLES = (
    SourceTable(
        1,
        "Table 1. North Region",
        231,
        (
            ("Operating margin", "8.2", "9.1", "%"),
            ("Net adjustment", "-120", "32", "USD"),
        ),
    ),
    SourceTable(
        2,
        "Table 2. South Region",
        98,
        (
            ("Operating margin", "2.4", "-3.6", "%"),
            ("Net adjustment", "64", "-75", "USD"),
        ),
    ),
)
COLUMNS = (72, 258, 348, 438, 540)
ROW_HEIGHT = 23


def table_bounds(table: SourceTable) -> list[int]:
    return [COLUMNS[0], table.top, COLUMNS[-1], table.top + ROW_HEIGHT * (1 + len(table.rows))]


def _draw_table(page: pymupdf.Page, table: SourceTable) -> None:
    page.insert_text((72, table.top - 13), table.caption, fontsize=11)
    x0, y0, x1, y1 = table_bounds(table)
    for x in COLUMNS:
        page.draw_line((x, y0), (x, y1), width=0.7)
    for row_index, cells in enumerate((HEADERS, *table.rows)):
        y = y0 + row_index * ROW_HEIGHT
        page.draw_line((x0, y), (x1, y), width=0.7)
        for x, text in zip(COLUMNS[:-1], cells, strict=True):
            page.insert_text((x + 6, y + 15), text, fontsize=11)
    page.draw_line((x0, y1), (x1, y1), width=0.7)


def write_source(path: Path) -> None:
    with pymupdf.open() as document:
        for table in TABLES:
            page = document.new_page(width=612, height=792)
            lines = [line for line in TEXT_LINES if line.page == table.page]
            for line in lines:
                if line.y < table.top:
                    page.insert_text((72, line.y), line.text, fontsize=line.size)
            _draw_table(page, table)
            for line in lines:
                if line.y > table.top:
                    page.insert_text((72, line.y), line.text, fontsize=line.size)
        document.save(path, no_new_id=True)


def write_plain_text(source: Path, destination: Path) -> None:
    with pymupdf.open(source) as document:
        pages = [page.get_text().strip() for page in document]
    destination.write_bytes(("\n\n".join(pages) + "\n").encode("utf-8"))
