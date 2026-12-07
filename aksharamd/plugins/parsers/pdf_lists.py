"""Recover aligned bullet lists from already ordered PDF text spans."""
from __future__ import annotations

from typing import NamedTuple

_BULLET_MARKERS = "\u2014\u2022"


class BulletListRange(NamedTuple):
    start: int
    stop: int
    items: list[list[dict]]


def _bullet_marker(span: dict) -> str:
    first = span["text"].lstrip()[:1]
    return first if first in _BULLET_MARKERS else ""


def _line_starts(spans: list[dict]) -> list[int]:
    starts = [0]
    for index, span in enumerate(spans[1:], 1):
        first = spans[starts[-1]]
        if abs(span["y"] - first["y"]) > first["size"] * 0.2:
            starts.append(index)
    return starts + [len(spans)]


def _bullet_text(line: list[dict]) -> list[dict]:
    first, *rest = line
    text = first["text"].lstrip()[1:].lstrip()
    return [{**first, "text": text}, *rest] if text else rest


def _same_text_style(a: dict, b: dict) -> bool:
    return all(a.get(style, False) == b.get(style, False) for style in ("bold", "italic", "mono"))


def find_bullet_lists(spans: list[dict]) -> list[BulletListRange]:
    """Require repeated line-leading markers; leave isolated dashes as prose."""
    if all(span.get("mono", False) for span in spans):
        return []
    if not any(_bullet_marker(span) for span in spans):
        return []

    starts = _line_starts(spans)
    runs: list[BulletListRange] = []
    line = 0
    while line < len(starts) - 1:
        origin = spans[starts[line]]
        marker = _bullet_marker(origin)
        if not marker:
            line += 1
            continue
        item = _bullet_text(spans[starts[line]:starts[line + 1]])
        if not item:
            line += 1
            continue

        items = [item]
        next_line = line + 1
        last_marker_line = line
        confirmed_hanging_indent = False
        hanging_x = None
        tolerance = origin["size"] * 0.25
        while next_line < len(starts) - 1:
            previous = spans[starts[next_line - 1]]
            first = spans[starts[next_line]]
            gap = first["y"] - previous["y"]
            if not 0 < gap <= previous["size"] * 1.8:
                break
            offset = first["x"] - origin["x"]
            next_marker = _bullet_marker(first)
            line_spans = spans[starts[next_line]:starts[next_line + 1]]
            if next_marker:
                if next_marker != marker or abs(offset) > tolerance:
                    break
                item = _bullet_text(line_spans)
                if not item:
                    break
                confirmed_hanging_indent = hanging_x is not None
                last_marker_line = next_line
                items.append(item)
            else:
                if (
                    not tolerance < offset <= 2 * origin["size"]
                    or (hanging_x is not None and abs(first["x"] - hanging_x) > tolerance)
                    or (not _same_text_style(first, items[-1][-1]))
                    or abs(first["size"] - origin["size"]) > tolerance
                ):
                    break
                hanging_x = first["x"]
                items[-1].extend(line_spans)
            next_line += 1

        if len(items) > 1:
            if next_line > last_marker_line + 1:
                marked_line = spans[starts[last_marker_line]:starts[last_marker_line + 1]]
                marked_right = max(span["bbox"][2] for span in marked_line)
                list_right = max(span["bbox"][2] for item in items[:-1] for span in item)
                # A new prose paragraph can start at a similar indent. After
                # the final marker, require an established hanging margin and
                # a line long enough to have plausibly wrapped.
                if not confirmed_hanging_indent or list_right - marked_right > 2 * origin["size"]:
                    items[-1] = _bullet_text(marked_line)
                    next_line = last_marker_line + 1
            runs.append(BulletListRange(starts[line], starts[next_line], items))
        line = next_line
    return runs
