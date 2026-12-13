"""Opt-in literal evidence for one observed PDF grid and one standalone pipe table."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from markdown_it import MarkdownIt

from . import source_candidate as sc
from .models import CandidateArtifact, SourceArtifact

Grid = tuple[tuple[str, ...], ...]
Position = tuple[int, int]
Status = Literal["supported", "contradicted", "missing", "unassessed"]


@dataclass(frozen=True)
class Finding:
    """One-based (row, column). Column one holds keys and row one holds headers."""

    status: Status
    reason: str
    source: Position | None = None
    candidate: Position | None = None


@dataclass(frozen=True)
class TableEvidence:
    source_hash: str
    candidate_hash: str
    page: int | None
    findings: tuple[Finding, ...]
    version: Literal["observed-grid-v1"] = "observed-grid-v1"
    table: int | None = None


def _cell(value: object) -> str:
    # None is a geometry gap, never an empty string.
    if not isinstance(value, (str, int, float)):
        raise ValueError("unsupported cell")
    return re.sub(r"[ \t\r\n]+", " ", str(value)).strip(" ")


def _valid(grid: Grid) -> bool:
    if len(grid) < 2 or len(grid[0]) < 2 or len(grid) * len(grid[0]) > sc.MAX_TABLE_CELLS:
        return False
    if any(len(row) != len(grid[0]) for row in grid):
        return False
    keys = [row[0] for row in grid[1:]]
    return bool(
        all(keys) and all(grid[0]) and len(set(keys)) == len(keys) and len(set(grid[0])) == len(grid[0])
    )


def _markdown(text: str) -> Grid:
    # markdown-it silently pads short rows and discards surplus cells. Check
    # the raw boundaries first, including a delimiter on both sides.
    if len(text) > 1_000_000 or "\x00" in text or "\\" in text:
        return ()
    if re.search(r"[^\S \t\r\n]", text) or sc._token_counts(text, sc.MAX_CANDIDATE_TOKENS)[2]:
        return ()
    lines = text.strip("\r\n").replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or "\r" in "".join(lines):
        return ()
    width = lines[0].count("|") - 1
    if width < 2 or width * (len(lines) - 1) > sc.MAX_TABLE_CELLS:
        return ()
    if any(
        not line.startswith("|") or not line.endswith("|") or line.count("|") != width + 1 for line in lines
    ):
        return ()
    for index, line in enumerate(lines):
        divider = all(re.fullmatch(r"[ \t]*:?-+:?[ \t]*", part) for part in line[1:-1].split("|"))
        if divider != (index == 1):
            return ()
    try:
        tokens = MarkdownIt().enable("table").parse(text)
    except Exception:
        return ()
    if not tokens or tokens[0].type != "table_open" or tokens[-1].type != "table_close":
        return ()
    rows: list[tuple[str, ...]] = []
    cells: list[str] = []
    for token in tokens:
        if token.type == "inline":
            if any(
                child.type
                not in {"text", "strong_open", "strong_close", "em_open", "em_close", "code_inline"}
                for child in token.children or ()
            ):
                return ()
            cells.append(_cell(sc._visible_inline_text(token)))
        elif token.type == "tr_close":
            if len(cells) != width:
                return ()
            rows.append(tuple(cells))
            cells = []
    return tuple(rows) if len(rows) == len(lines) - 1 else ()


def _compare(source: Grid, candidate: Grid) -> tuple[Finding, ...]:
    if not _valid(source) or not _valid(candidate):
        return (Finding("unassessed", "ambiguous-or-unsupported-grid"),)
    if len(source[0]) != len(candidate[0]):
        # Locate the first cell after the boundary that moved.
        first = min(len(source[0]), len(candidate[0]))

        def boundary(grid: Grid) -> Position:
            return (2, 1) if len(grid[0]) == first else (1, first + 1)

        return (Finding("contradicted", "column-boundary", boundary(source), boundary(candidate)),)
    found = []
    columns = {label: i for i, label in enumerate(candidate[0], 1)}
    rows = {row[0]: i for i, row in enumerate(candidate[1:], 2)}
    for c, label in enumerate(source[0], 1):
        col = columns.get(label)
        if col != c:
            found.append(Finding("contradicted", "header", (1, c), (1, col or c)))
    for r, row in enumerate(source[1:], 2):
        index = rows.get(row[0])
        if index is None:
            found.append(Finding("missing", "row-key", (r, 1)))
            continue
        if index != r:
            found.append(Finding("contradicted", "row-position", (r, 1), (index, 1)))
        for c, value in enumerate(row[1:], 2):
            j = columns.get(source[0][c - 1])
            if j is None or j == 1:
                continue
            other = candidate[index - 1][j - 1]
            if other != value:
                reason = "case" if value.casefold() == other.casefold() else "literal"
                if not other or not value:
                    reason = "candidate-empty" if not other else "source-empty"
                found.append(Finding("contradicted", reason, (r, c), (index, j)))
    keys = {row[0] for row in source[1:]}
    for key, index in rows.items():
        if key not in keys:
            found.append(Finding("contradicted", "extra-row", None, (index, 1)))
    return tuple(found) or (Finding("supported", "observed-grid"),)


def compare_table(*, source: SourceArtifact, candidate: CandidateArtifact) -> TableEvidence:
    """Report differences only within the detected, eligible grid."""
    source = source.model_copy()
    candidate = candidate.model_copy()
    sc._revalidate_artifact_identity(source, "source")
    sc._revalidate_artifact_identity(candidate, "candidate")
    hashes = (source.content_hash, candidate.content_hash)

    def unknown(reason: str) -> TableEvidence:
        return TableEvidence(*hashes, None, (Finding("unassessed", reason),))

    if candidate.original_source_hash is not None and candidate.original_source_hash != source.content_hash:
        return unknown("source-binding")
    if candidate.declared_truncated is not False:
        return unknown("candidate-truncated")
    text, error = sc._candidate_text(candidate)
    if error or text is None or candidate.media_type != "text/markdown":
        return unknown("candidate-unavailable")
    target = _markdown(text)
    if not _valid(target):
        return unknown("candidate-grid")
    grids: list[Grid] = []

    def capture(rows):
        grids.append(tuple(tuple(_cell(value) for value in row) for row in rows))

    observation, tables = sc._pdf_observations(source, capture=capture)
    if observation.error or tables.error or len(grids) != 1 or not _valid(grids[0]):
        return unknown("source-grid")
    if sc._token_counts(observation.text, sc.MAX_SOURCE_TOKENS)[2]:
        return unknown("source-token-limit")
    return TableEvidence(*hashes, tables.pages[0], _compare(grids[0], target), table=1)
