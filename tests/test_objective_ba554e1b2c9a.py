"""Frozen synthetic grids. Coordinates in fixtures are zero based."""

from __future__ import annotations

import pymupdf
import pytest

from aksharamd.assessment import (
    Assessor,
    RequiredLiteralRelationship,
    TaskProfile,
    Verdict,
    assess_source_candidate,
)
from aksharamd.assessment import source_candidate as sc
from aksharamd.assessment.table_fidelity import Finding, _cell, _compare, _markdown, compare_table
from tests.test_source_candidate_assessment import _candidate, _source

LAYOUTS = [
    (
        [
            ["Node", "Zone", "Trim", "Bias", "Limit"],
            ["N1", "Red", "0", "+2.70 mV", "10"],
            ["N2", "Blue", "1", "-8.00 mV", "20"],
            ["N3", "Gray", "2", "3.50 mV", "30"],
        ],
        2,
        3,
        4,
    ),
    (
        [
            ["Metric", "2024", "2025", "Region"],
            ["Output", "8.2 mW", "9.1 mW", "North"],
            ["Delta", "-120 mW", "32 mW", "South"],
        ],
        2,
        1,
        3,
    ),
    ([["Probe", "Offset"], ["Red", "-0.50 mV"], ["Blue", "0"]], 1, 1, 3),
    (
        [["Line", "Mode", "Current"], ["A", "Idle", "0"], ["B", "Load", "-2.30 mA"], ["C", "Peak", "7"]],
        2,
        2,
        4,
    ),
]


def pdf(grid, merged=False):
    with pymupdf.open() as doc:
        # Sparse three-row grids can be missed or split by layout analysis.
        # Use compact leading and a visible header, keeping all authored cells.
        compact = len(grid) == 3
        width, height, size = (66, 20, 12) if compact else (100, 36, 9)
        left, baseline = (46, 64.2) if compact else (48, 72)
        right = 40 + width * len(grid[0])
        bottom = 50 + height * len(grid)
        page = doc.new_page()
        for y in range(50, bottom + 1, height):
            page.draw_line((40, y), (right, y))
        for x in range(40, right + 1, width):
            if merged and len(grid[0]) == 5 and x == 440:
                page.draw_line((x, 50), (x, 122))
                page.draw_line((x, 158), (x, bottom))
                continue
            gap = merged and len(grid[0]) != 5 and x == 40 + width
            page.draw_line((x, 50 + height if gap else 50), (x, bottom))
        for r, row in enumerate(grid):
            font = "hebo" if compact and r == 0 else "helv"
            for c, value in enumerate(row):
                if value is not None and value != "":
                    page.insert_text(
                        (left + width * c, baseline + height * r), str(value), fontsize=size, fontname=font
                    )
        return _source(doc.tobytes(no_new_id=True))


def md(grid):
    rows = [grid[0], ["---"] * len(grid[0]), *grid[1:]]
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def variants(grid, r, c, width):
    flat = [v for row in grid for v in row]
    for name in ("same", "wrapped", "case", "shape", "sign", "missing", "duplicate", "merged"):
        rows = [row[:] for row in grid]
        value = grid[r][c]
        if name == "wrapped":
            rows[r][c] = f"*{value}*" if len(grid[0]) == 5 else f"**{value}**"
        if name == "case":
            rows[r][c] = value.replace("m", "M")
        if name == "sign":
            rows[r][c] = value.replace("-", "+") if len(grid[0]) == 5 else value.removeprefix("-")
        if name == "shape":
            rows = [flat[i : i + width] for i in range(0, len(flat), width)]
        if name == "missing":
            rows.pop(r)
        if name == "duplicate":
            rows[3 if len(grid[0]) == 5 else (1 if r != 1 else 2)][0] = grid[r][0]
        yield name, rows


def observed_geometry(source):
    """Observe the actual backend grid independently of either assessment."""
    with pymupdf.open(stream=source.data, filetype="pdf") as doc:
        page = doc[0]
        tables = page.find_tables(paths=page.get_drawings()).tables
        return pymupdf.VersionBind, [(table.header.external, table.extract()) for table in tables]


@pytest.mark.parametrize("grid,r,c,width", LAYOUTS)
def test_incumbent(grid, r, c, width):
    source = pdf(grid)
    profile = TaskProfile(
        purpose="Check literal",
        required_relationships=[
            RequiredLiteralRelationship(
                first_literal=grid[r][0], second_literal=grid[r][c], case_sensitive=True
            )
        ],
    )
    for name, rows in variants(grid, r, c, width):
        original = pdf(grid, True) if name == "merged" else source
        candidate = _candidate(md(rows), source_hash=original.content_hash)
        result = assess_source_candidate(source=original, candidate=candidate).source_comparison
        task = Assessor().assess(source=original, candidate=candidate, task_profile=profile)
        literal = task.dimensions["task_suitability"].verdict
        print(name, [d.verdict.value for d in result.detectors], result.verdict.value, literal.value)
        if name in ("same", "case", "shape"):
            assert result.detectors[-1].verdict == Verdict.PASS, observed_geometry(original)
            assert (literal == Verdict.PASS) == (name != "case")


def test_legacy_falsey_inputs():
    assert [sc._normalize_cell(x) for x in (None, "", 0, 0.0, False, "0")] == ["", "", "", "", "", "0"]


@pytest.mark.parametrize("grid,r,c,width", LAYOUTS)
@pytest.mark.parametrize("geometry", [False, True])
def test_paired(grid, r, c, width, geometry):
    source = pdf(grid) if geometry else None
    pos = (r + 1, c + 1)
    small, large = (2, 1), (1, min(width, len(grid[0])) + 1)
    expected = {
        "same": Finding("supported", "observed-grid"),
        "wrapped": Finding("supported", "observed-grid"),
        "case": Finding("contradicted", "case", pos, pos),
        "shape": Finding(
            "contradicted", "column-boundary", *((small, large) if len(grid[0]) < width else (large, small))
        ),
        "sign": Finding("contradicted", "literal", pos, pos),
        "missing": Finding("missing", "row-key", (r + 1, 1)),
        "duplicate": Finding("unassessed", "candidate-grid"),
        "merged": Finding("unassessed", "source-grid"),
    }
    for name, rows in variants(grid, r, c, width):
        if not geometry:
            g = tuple(tuple(row) for row in grid) if name != "merged" else ()
            result = _compare(g, _markdown(md(rows)))
            if name in ("duplicate", "merged"):
                assert result[0].status == "unassessed"
            else:
                assert result[0] == expected[name]
            continue
        original = pdf(grid, True) if name == "merged" else source
        candidate = _candidate(md(rows))
        receipt = compare_table(source=original, candidate=candidate)
        assert receipt.version == "observed-grid-v1"
        assert (receipt.source_hash, receipt.candidate_hash) == (
            original.content_hash,
            candidate.content_hash,
        )
        assert receipt.findings[0] == expected[name], observed_geometry(original)
        if name not in ("duplicate", "merged"):
            assert (receipt.page, receipt.table) == (1, 1)
        assert grid[r][c] not in repr(receipt)


@pytest.mark.parametrize(
    "value", ["-5.00 mV", "+0.50 mV", "-0.50 MV", "-0.5 mV", "-0.50e3 mV", "-0.50 \u03bcV", "0", ""]
)
def test_literal_changes(value):
    original = (("ID", "Voltage"), ("A", "-0.50 mV"))
    result = _compare(original, (original[0], ("A", value)))
    assert result[0].status == "contradicted"
    assert result[0].source == result[0].candidate == (2, 2)


def test_values_and_relationships():
    assert [_cell(x) for x in ("", 0, 0.0, False, "0")] == ["", "0", "0.0", "False", "0"]
    with pytest.raises(ValueError):
        _cell(None)
    g = (("ID", "X", "Y"), ("a", "0", ""), ("b", "2", "3"))
    assert _compare(g, (g[0], ("a", "", "0"), g[2])) == (
        Finding("contradicted", "candidate-empty", (2, 2), (2, 2)),
        Finding("contradicted", "source-empty", (2, 3), (2, 3)),
    )
    assert _compare(g, (g[0], g[2], g[1]))[0] == Finding("contradicted", "row-position", (2, 1), (3, 1))
    assert _compare(g, (("ID", "Y", "X"), *g[1:]))[0] == Finding("contradicted", "header", (1, 2), (1, 3))
    assert _compare(g, (g[0], ("a", "0"), g[2]))[0].status == "unassessed"


def test_fail_closed(monkeypatch):
    grid = LAYOUTS[2][0]
    source = pdf(grid)
    text = md(grid)

    def check(original, candidate):
        assert compare_table(source=original, candidate=candidate).findings[0].status == "unassessed"

    for bad in (
        text + "\n\n" + text,
        text + "\n" + md([["ID", "Unit"], ["P", "7"]]),
        text[:-1],
        text.replace("0 |", "0 | extra |"),
        text.replace("0 |", "0\u00a0 |"),
        text.replace("Offset", "Probe"),
        text.replace("Red", "<b>Red</b>"),
        text.replace("Blue", "![Blue](x)"),
    ):
        check(source, _candidate(bad))
    for rows in (grid, grid[:-1]):
        incomplete = _candidate(md(rows))
        incomplete.declared_truncated = True
        check(source, incomplete)
    check(source, _candidate(text, source_hash="a" * 64))
    check(_source(b"invalid"), _candidate(text))
    with pymupdf.open() as doc:
        doc.new_page()
        check(_source(doc.tobytes()), _candidate(text))
    with pymupdf.open(stream=source.data, filetype="pdf") as doc:
        doc.fullcopy_page(0)
        check(_source(doc.tobytes()), _candidate(text))
    for artifact in (source, _candidate(text)):
        artifact.data += b"x"
        with pytest.raises(ValueError):
            compare_table(
                source=artifact if artifact is source else pdf(grid),
                candidate=_candidate(text) if artifact is source else artifact,
            )
    for limit in (
        "MAX_SOURCE_TOKENS",
        "MAX_CANDIDATE_TOKENS",
        "MAX_TABLE_CELLS",
        "MAX_DRAWING_COMMANDS",
        "MAX_SOURCE_BYTES",
        "MAX_CANDIDATE_BYTES",
    ):
        with monkeypatch.context() as ctx:
            ctx.setattr(sc, limit, 1)
            check(pdf(grid), _candidate(text))


def test_typed_pdf_control():
    source = pdf([["Key", "Value"], ["first", 0], ["second", False]])
    text = md([["Key", "Value"], ["first", "0"], ["second", "False"]])
    assert compare_table(source=source, candidate=_candidate(text)).findings[0].status == "supported"
    assert (
        compare_table(source=source, candidate=_candidate(text.replace("0", ""))).findings[0].reason
        == "candidate-empty"
    )


@pytest.mark.parametrize("grid", [layout[0] for layout in LAYOUTS])
def test_backend_preserves_authored_grid(grid):
    version, observed = observed_geometry(pdf(grid))
    assert observed == [(False, grid)], version


def test_detection_passes(monkeypatch):
    grid = LAYOUTS[1][0]
    source = pdf(grid)
    candidate = _candidate(md(grid), source_hash=source.content_hash)
    original = pymupdf.Page.find_tables
    calls = []

    def counted(page, *args, **kwargs):
        calls.append(page.number)
        return original(page, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "find_tables", counted)
    for sequence in ((compare_table,), (assess_source_candidate,), (assess_source_candidate, compare_table)):
        calls.clear()
        for assess in sequence:
            assess(source=source, candidate=candidate)
        assert calls == [0] * len(sequence)
