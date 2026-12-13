"""D-06A. Keep full compilations distinct from injected downstream states."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

from aksharamd.compiler import Compiler
from aksharamd.context import CompilationContext
from aksharamd.models.block import Block, BlockType
from aksharamd.models.document import Document
from aksharamd.plugins.parsers import pdf
from tests.test_parsers.test_pdf_tables import _table_block

CODE = "W_RULED_GRID_REVIEW"


def species(compact=False):
    x, y = (40, 50) if compact else (72, 125)
    with pymupdf.open() as doc:
        if compact:
            page = doc.new_page(width=280, height=280)
            page.insert_text((40, 250), "This summary records species in two habitats.", fontsize=10)
            page.insert_text((40, 224), "Each species was recorded this spring.", fontsize=10)
        else:
            page = doc.new_page()
            page.insert_text(
                (72, 70),
                "The following sample records observations at the south end of the nature reserve.",
                fontsize=10,
            )
        for i in range(4):
            page.draw_line((x, y + 36 * i), (x + 200, y + 36 * i))
        page.draw_line((x + 100, y), (x + 100, y + 108))
        for r, row in enumerate([["Species", "Count"], ["fox", "17"], ["hare", "32"]]):
            for c, v in enumerate(row):
                page.insert_text((x + 8 + 100 * c, y + 22 + 36 * r), v, fontsize=9)
        return doc.tobytes(no_new_id=True)


def test_natural_omission_and_existing_alert(tmp_path):
    # One silent miss and one existing geometry alert on both observed
    # backends. Which layout triggered the latter differed across versions.
    outcomes = []
    for compact in (False, True):
        path = tmp_path / f"species-{compact}.pdf"
        path.write_bytes(species(compact))
        ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
        assert not ctx.validation.errors
        assert not any(b.type == BlockType.TABLE for b in ctx.document.blocks)
        output = Path(ctx.output_dir)
        text = (output / "document.md").read_text(encoding="utf-8")
        assert all(value in text for value in ("Species", "Count", "fox", "17", "hare", "32"))
        issues = json.loads((output / "validation.json").read_text(encoding="utf-8"))["issues"]
        (warning,) = issues
        outcomes.append(warning["code"])
        if warning["code"] == CODE:
            rejected = ctx.document.metadata["table_rejected_candidates_by_page"][1]
            assert any(
                c["strategy"] == "hrule" and "word_fragment" in c["rejection_reasons"]
                for c in rejected
            )
            assert ctx.manifest.readiness_score == 87
            assert warning["page"] == 1
            assert warning["metadata"] == {
                "warning_maturity": "experimental",
                "reason": "populated_ruled_grid",
            }
            assert "fox" not in warning["message"]
            assert "Page 1" in warning["message"]
            assert ctx.manifest.warning_codes.count(CODE) == 1
        else:
            assert ctx.manifest.readiness_score == 69
    assert sorted(outcomes) == sorted([CODE, "W_TABLE_GEOMETRY_LOSS"])


def _grid(rows, kind="grid", left=54, top=90, width=96, height=32):
    with pymupdf.open() as doc:
        page = doc.new_page()
        bottom = top + len(rows) * height
        right = left + len(rows[0]) * width
        if kind == "frame":
            page.draw_rect((left, top, right, bottom))
        elif kind != "prose":
            if kind != "rules":
                for x in range(left, right + 1, width):
                    page.draw_line((x, top), (x, bottom))
            for y in range(top, bottom + 1, height):
                page.draw_line((left, y), (right, y))
        if kind == "chart":
            for i, label in enumerate(("10", "20", "30")):
                page.insert_text((30, 110 + i * 32), label)
            page.insert_text((80, bottom + 20), "Quarter")
        if kind == "blank":
            page.insert_text((60, 60), "Empty template")
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                if value:
                    page.insert_text((left + 6 + width * c, top + 16 + height * r), value, fontsize=10)
        spans = [
            {"text": s["text"], "bbox": s["bbox"]}
            for block in page.get_text("dict")["blocks"]
            for line in block["lines"]
            for s in line["spans"]
        ]
        out = []
        pdf._has_ruled_table(page, spans=spans, evidence=out)
        return any(out)


def _review(hint, blocks, page=2, prior=None):
    ctx = CompilationContext(source="synthetic.pdf")
    ctx.document = Document(source=ctx.source, file_type="pdf", pages=max(page, 3), blocks=blocks)
    if prior:
        ctx.warn(prior, f"Page {page}: existing warning", page=page)
    setattr(ctx, "_native_grid_pages", {page} if hint else set())
    validator = pdf._RuledGridReview()
    validator.execute(ctx)
    validator.execute(ctx)
    return [(w.code, w.page) for w in ctx.validation.warnings]


SPECIES = [["Species", "Count"], ["Otter", "17"], ["Eagle", "32"]]
SITE = [["Site", "pH", "Temp"], ["West", "7", "18"], ["East", "6", "22"]]
BLANK = [["", ""], ["", ""], ["", ""]]


@pytest.mark.parametrize(
    "rows,state",
    [
        (SPECIES, "prose"),
        (SITE, "rejected"),
        ([["Item", "Stock"], ["Bins", "12"], ["Pens", "21"]], "empty"),
        ([["Period", "Net"], ["Q1", "-2"], ["Q2", "+7"]], "neighbor"),
        ([["Unit", "Cost"], ["A", "$2"], ["B", "$3"], ["C", "$8"]], "existing"),
        ([["Region", "State"], ["West", "Open"], ["North", "Closed"]], "text"),
    ],
)
def test_uncovered(rows, state):
    hint = _grid(rows)
    assert hint
    blocks = [Block(type=BlockType.PARAGRAPH, page=2, content=" ".join(sum(rows, [])))]
    if state == "empty":
        blocks = []
    if state == "neighbor":
        blocks.append(_table_block(SPECIES, page=1))
    prior = "W_TABLE_EXPECTED_NOT_EXTRACTED" if state == "existing" else None
    assert _review(hint, blocks, prior=prior) == [(prior or CODE, 2)]


@pytest.mark.parametrize("state", ["direct", "three", "first", "continuation", "legacy", "mixed"])
def test_covered(state):
    rows = SITE if state == "three" else SPECIES
    blocks = [_table_block(rows, page=2)]
    target = 2
    if state in ("first", "continuation", "legacy"):
        blocks = pdf._stitch_page_break_tables([_table_block(rows, page=1), *blocks], {1: 792, 2: 792})
        assert len(blocks) == 1
        if state == "legacy":
            blocks[0].table_data.stitching = None
        if state == "first":
            target = 1
    if state == "mixed":
        blocks.append(Block(type=BlockType.PARAGRAPH, page=2, content="Additional details"))
    assert _grid(rows)
    assert _review(True, blocks, target) == []


@pytest.mark.parametrize(
    "rows,kind",
    [
        (BLANK, "chart"),
        (SPECIES, "frame"),
        ([["Name", ""], ["City", ""], ["Zip", ""]], "form"),
        (SPECIES, "prose"),
        (SPECIES, "rules"),
        (BLANK, "blank"),
    ],
)
def test_non_table(rows, kind):
    hint = _grid(rows, kind)
    assert not hint
    assert not _review(hint, [])


def test_limits_and_empty_page_alert():
    assert not pdf._populated_grid([(1, 2, 3)] * 257, [(1, 2, 3)], [{}])
    assert _review(True, [], prior="MISSING_PAGE") == [("MISSING_PAGE", 2)]


# Frozen by QA before implementation. The source geometry is real, while
# downstream omissions here are supplied controls, never natural misses.
@pytest.mark.parametrize(
    "case,page,rows,x,y,width,height,state,count",
    [
        [
            "U7",
            1,
            [
                ["Channel", "Gain", "Loss"],
                ["East", "15.7", "0.3"],
                ["West", "12.2", "0.8"],
                ["North", "11.4", "1.3"],
            ],
            65,
            112,
            89,
            25,
            "no-block",
            1,
        ],
        [
            "U8",
            3,
            [["Material", "Mass (g)"], ["Copper", "8.0"], ["Tin", "2.5"], ["Lead", "3.4"], ["Zinc", "1.8"]],
            87,
            77,
            130,
            34,
            "paragraph-only",
            1,
        ],
        [
            "C7",
            2,
            [["Part", "Length", "Width"], ["A10", "10", "15"], ["B75", "23", "18"], ["R04", "8", "5"]],
            70,
            190,
            100,
            27,
            "typed-stitched-from-1",
            0,
        ],
        [
            "C8",
            4,
            [["Taxon", "Count"], ["Oak", "10"], ["Ash", "21"], ["Birch", "4"]],
            103,
            165,
            103,
            26,
            "legacy-stitched-from-3",
            0,
        ],
        [
            "N7",
            1,
            [["Name", ""], ["Address", ""], ["Telephone", ""], ["Signature", ""]],
            69,
            91,
            147,
            35,
            "ruled-blank-form",
            0,
        ],
        [
            "N8",
            2,
            [
                ["First section", "Second item"],
                ["An oak stood", "The ash grew"],
                ["by the gate.", "near the river."],
            ],
            65,
            211,
            164,
            28,
            "two-columns-border-only",
            0,
        ],
    ],
)
def test_independent_controls(case, page, rows, x, y, width, height, state, count):
    hint = _grid(rows, "frame" if case == "N8" else "grid", x, y, width, height)
    assert hint == (case[0] != "N")
    blocks = []
    if state == "paragraph-only":
        blocks = [Block(type=BlockType.PARAGRAPH, page=page, content=" ".join(sum(rows, [])))]
    if case[0] == "C":
        blocks = pdf._stitch_page_break_tables(
            [_table_block(rows, page=page - 1), _table_block(rows, page=page)], {page - 1: 792, page: 792}
        )
        assert len(blocks) == 1
        td = blocks[0].table_data
        if case == "C8":
            td.stitching = None
        else:
            td.metadata.pop("source_pages")
    assert _review(hint, blocks, page) == [(CODE, page)] * count


def test_existing_page_diagnostic_and_adapter():
    ctx = CompilationContext(source="synthetic.pdf")
    ctx.document = Document(source=ctx.source, file_type="pdf", pages=3, blocks=[])
    setattr(ctx, "_native_grid_pages", {1, 2})
    ctx.document.metadata["table_expectation_diagnostics"] = {"pages_expected_not_extracted": [1]}
    ctx.warn("W_TABLE_EXPECTED_NOT_EXTRACTED", "Page 1: table expected but not extracted")
    ctx.parser_provided_via_adapter = True
    pdf._RuledGridReview().execute(ctx)
    assert len(ctx.validation.warnings) == 1
    ctx.parser_provided_via_adapter = False
    pdf._RuledGridReview().execute(ctx)
    assert [(w.code, w.page) for w in ctx.validation.warnings] == [
        ("W_TABLE_EXPECTED_NOT_EXTRACTED", None),
        (CODE, 2),
    ]
