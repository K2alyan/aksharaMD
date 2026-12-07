from __future__ import annotations

from unittest.mock import MagicMock

import pymupdf
import pytest

from aksharamd.models.block import BlockType
from aksharamd.models.table import ExtractionMethod
from aksharamd.plugins.parsers.pdf import _extract_raw_page, _process_raw_page
from aksharamd.plugins.parsers.pdf_tables.aligned_rows import extract_aligned_rows

_RULE_BOX = (20, 50, 335, 137)
_HEADER_RULE = 72


@pytest.mark.parametrize("defect", [None, "misaligned", "hidden"])
def test_reconstruct_native_rows_between_rules(defect):
    with pymupdf.open() as document:
        page = document.new_page(width=355, height=155)
        page.insert_text((28, 49), "Table 1. EU countries", fontsize=9)
        for y in (_RULE_BOX[1], _HEADER_RULE, _RULE_BOX[3]):
            page.draw_line((_RULE_BOX[0], y), (_RULE_BOX[2], y))
        rows = (
            ("Country", "Area (km²)", "Official Language"),
            ("Belgium", "30,689", "Dutch, French, German"),
            ("Czech Republic", "78,866", "Czech"),
        )
        for baseline, row in zip((66, 93, 116), rows):
            for x, text in zip((30, 145, 225), row):
                y = baseline
                if defect == "misaligned" and text == "78,866":
                    x = 220
                    y -= 5
                render_mode = 3 if defect == "hidden" and text == "78,866" else 0
                page.insert_text((x, y), text, fontsize=10, render_mode=render_mode)

        table = extract_aligned_rows(page, _RULE_BOX, _HEADER_RULE, page_num=1)

    if defect:
        assert table is None
        return

    assert table is not None
    assert table.page == 1
    assert table.header_rows == [0]
    assert table.extraction_method is ExtractionMethod.PDF_BOOKTABS
    assert not table.missing_coordinates()
    assert [[c.text for c in table.cells if c.row == row] for row in range(table.row_count)] == [
        list(row) for row in rows
    ]
    assert table.bbox is not None
    assert (table.bbox.x0, table.bbox.y0, table.bbox.x1, table.bbox.y1) == _RULE_BOX
    cell = table.cells[4]
    assert cell.bbox is not None
    assert cell.bbox.x0 == 145
    assert cell.bbox.y0 > _HEADER_RULE
    assert cell.bbox.coordinate_space == "pdf_points"


def test_preserve_ligatures_superscript_and_spaces_across_native_spans():
    def line(x0, x1, baseline, fragments):
        spans = [
            {"text": text, "flags": flags, "origin": (x0, baseline)}
            for text, flags in fragments
        ]
        return {"dir": (1.0, 0.0), "bbox": (x0, baseline - 9, x1, baseline + 2), "spans": spans}

    page = MagicMock(spec=pymupdf.Page)
    page.get_text.return_value = {
        "blocks": [
            {"lines": [
                line(33, 91, 65, [("Area (km", 0), ("2", pymupdf.TEXT_FONT_SUPERSCRIPT), (")", 0)]),
                line(160, 260, 65, [("Oﬃcial", 0), (" ", 0), ("Language", 0)]),
                line(50, 77, 88, [("30,689", 0)]),
                line(135, 270, 88, [("Dutch, ", 0), ("French,", 0), (" German", 0)]),
                line(50, 77, 116, [("78,866", 0)]),
                line(170, 203, 116, [("Czech", 0)]),
            ]},
        ],
    }
    table = extract_aligned_rows(page, _RULE_BOX, _HEADER_RULE, page_num=3)

    assert table is not None
    assert [cell.text for cell in table.cells] == [
        "Area (km²)", "Official Language", "30,689", "Dutch, French, German", "78,866", "Czech"
    ]


def test_reject_cell_crossing_side_rule():
    with pymupdf.open() as document:
        page = document.new_page(width=390, height=160)
        for baseline, row in (
            (66, ("Country", "Language")),
            (93, ("Belgium", "Dutch, French, German")),
            (116, ("Czech Republic", "Czech")),
        ):
            page.insert_text((30, baseline), row[0], fontsize=10)
            page.insert_text((255, baseline), row[1], fontsize=10)

        assert extract_aligned_rows(page, _RULE_BOX, _HEADER_RULE, page_num=1) is None


def test_aligned_table_preserves_a_separate_legacy_rule_group():
    with pymupdf.open() as document:
        page = document.new_page(width=355, height=360)
        caption = "Table 1. EU countries"
        page.insert_text((28, 49), caption, fontsize=9)
        for y in (50, 72, 137):
            page.draw_line((20, y), (335, y))
        for baseline, row in (
            (66, ("Country", "Area", "Language")),
            (93, ("Belgium", "30,689", "Dutch")),
            (116, ("Denmark", "42,951", "Danish")),
        ):
            for x, text in zip((30, 145, 225), row):
                page.insert_text((x, baseline), text, fontsize=10)

        for y in (200, 222, 250, 280):
            page.draw_line((40, y), (275, y))
        for baseline, row in (
            (215, ("Department", "Budget")),
            (239, ("Engineering", "2000")),
            (266, ("Operations", "1500")),
        ):
            for x, text in zip((50, 170), row):
                page.insert_text((x, baseline), text, fontsize=10)

        raw = _extract_raw_page(document, 1)
        _, blocks, _, _ = _process_raw_page(raw, set(), median=10)

    assert len(raw.tables) == 2
    assert [table["table_data"].cells[0].text for table in raw.tables] == ["Country", "Department"]
    assert [(block.type, block.content) for block in blocks[:1]] == [(BlockType.CAPTION, caption)]
    assert [block.type for block in blocks[1:]] == [BlockType.TABLE, BlockType.TABLE]
