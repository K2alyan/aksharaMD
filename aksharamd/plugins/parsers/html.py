from __future__ import annotations

import base64 as _b64
import re
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

import chardet
from bs4 import BeautifulSoup, CData, Comment, NavigableString, Tag

from ...context import CompilationContext
from ...models.asset import Asset
from ...models.block import Block, BlockType, ExtractionConfidence
from ...models.document import Document
from ...models.table import ExtractionMethod, TableCell, TableData
from ...utils import escape_tag_openers, literal_line, single_line
from ..base import ParserPlugin
from ..registry import register_parser

if TYPE_CHECKING:
    from ...models.key_value import KeyValueGroup

_MAX_LOCAL_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB cap for local images


_MAX_IMAGE_ATTEMPTS = 20
_MAX_DOCUMENT_IMAGE_BYTES = 20 * 1024 * 1024


def _raster_signature(data: bytes) -> bool:
    return data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"II*\0", b"MM\0*")) or (
        data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    )


def _extract_image_bytes(src: str, source_path: Path | None, *, remaining: int | None = None) -> bytes | None:
    limit = _MAX_LOCAL_IMAGE_BYTES if remaining is None else min(remaining, _MAX_LOCAL_IMAGE_BYTES)
    if not src or limit <= 0 or single_line(src) != src or any(ord(c) < 32 for c in src):
        return None
    if src.startswith("data:"):
        try:
            if len(src) > 4 * ((limit + 2) // 3) + 256:
                return None
            header, encoded = src.split(",", 1)
            mime = header.split(";")[0].replace("data:", "").lower()
            if not mime.startswith("image/") or mime in ("image/svg+xml",):
                return None
            # Add padding in case it's missing
            encoded += "=" * (-len(encoded) % 4)
            data = _b64.b64decode(encoded)
            return data if len(data) <= limit else None
        except Exception:
            return None
    if ":" in src or src.startswith(("/", "\\")):
        return None  # don't fetch remote URLs — keeps MCP server lightweight
    if source_path is not None:
        try:
            safe_root = source_path.parent.resolve()
            img_path = (safe_root / src).resolve()
            # Guard against path traversal via symlinks or ../.. sequences
            if not img_path.is_relative_to(safe_root):
                return None
            if img_path.exists() and img_path.is_file():
                with img_path.open("rb") as stream:
                    data = stream.read(limit + 1)
                return data if len(data) <= limit and _raster_signature(data) else None
        except Exception:
            pass
    return None


_GH_ADMONITION_RE = re.compile(r"^\[!(NOTE|WARNING|TIP|IMPORTANT|CAUTION|DANGER)\]", re.IGNORECASE)
_ADMONITION_CLASSES = frozenset({"note", "warning", "tip", "important", "caution", "danger", "error", "admonition"})

_SKIP_TAGS = {
    "nav", "header", "aside", "script", "style",
    "noscript", "iframe", "form", "menu", "menuitem", "template",
}

# CSS class patterns for navigation/boilerplate elements not captured by tag names.
# Covers Wikipedia navboxes, hatnotes, MediaWiki edit-section links, and common
# sidebar/noprint patterns used across many CMS platforms.
_SKIP_CLASSES = re.compile(
    r"\b(navbox|navbox-inner|navbox-subgroup|hatnote|"
    r"sidebar|mw-editsection|noprint|navigation-not-searchable)\b"
)
# footer is NOT skipped — it often contains meaningful metadata (dates, org names,
# copyright). Navigation noise inside footers is handled by the cleaner stage.
_HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
_CONTAINER_TAGS = {
    "div", "section", "article", "main", "body", "figure",
    "details", "summary", "span", "label",
}
_STRUCTURAL_TAGS = (
    set(_HEADING_TAGS) | {"p", "pre", "table", "ul", "ol", "blockquote", "img", "hr", "dl"}
)


def _read_file(path: Path) -> str:
    raw = path.read_bytes()
    enc = chardet.detect(raw).get("encoding") or "utf-8"
    return raw.decode(enc, errors="replace")


# Bound the rendered rectangle too: sparse rows still allocate a dense display.
_MAX_GRID_COLUMNS = 1024
_MAX_GRID_SLOTS = 100_000
_MAX_DOCUMENT_SLOTS = 2_000_000


class _GridBudget:
    """Charge expanded area before constructing a dense table display."""

    def __init__(self) -> None:
        self.remaining = _MAX_DOCUMENT_SLOTS


class _UnsupportedSpan(ValueError):
    """A bounded, non-overlapping grid cannot represent the source cells."""


def _html_table_to_tabledata(
    table: Tag, page: int | None = None, *, budget: _GridBudget | None = None,
) -> TableData | None:
    """Parse an HTML <table> into TableData with rowspan/colspan normalization."""
    # Only direct rows belong to this grid. Nested tables contribute text
    # inside their parent cell, never additional rows or headers.
    headers: list[Tag] = []
    body: list[Tag] = []
    footers: list[Tag] = []
    sections = {"thead": headers, "tbody": body, "tfoot": footers}
    for child in table.children:
        if not isinstance(child, Tag):
            continue
        if child.name == "tr":
            body.append(child)
        elif child.name in sections:
            sections[child.name].extend(
                row for row in child.find_all("tr", recursive=False) if isinstance(row, Tag)
            )
    thead_row_count = len(headers)
    all_trs = headers + body + footers

    if not all_trs:
        return None
    # A recovered row outside a section or inside another row cannot be
    # assigned coordinates reliably. Ignore rows owned by nested tables.
    owned = {id(row) for row in all_trs}
    pending = [(node, False) for node in reversed(table.contents)]
    while pending:
        node, in_cell = pending.pop()
        if _visible_string(node) and not in_cell and node.strip():
            raise _UnsupportedSpan
        if not isinstance(node, Tag):
            continue
        if node.name == "table":
            if not in_cell:
                raise _UnsupportedSpan
            continue
        if node.name == "tr" and id(node) not in owned:
            raise _UnsupportedSpan
        if node.name in {"td", "th"} and id(node.parent) not in owned:
            raise _UnsupportedSpan
        inside = in_cell or node.name in {"td", "th"} or (node.name == "caption" and node.parent is table)
        pending.extend((part, inside) for part in reversed(node.contents))

    # Grid normalization: track occupied positions for rowspan/colspan
    grid_occupied: dict[tuple[int, int], bool] = {}
    table_cells: list[TableCell] = []
    max_col = 0
    row_count = len(all_trs)

    # TableData models explicit source rows only. A cell cannot occupy slots
    # in a different row group, even when two tbody elements look identical.
    group_end = 0
    for r_idx, tr in enumerate(all_trs):
        if r_idx == group_end:
            group_end += 1
            while group_end < row_count and all_trs[group_end].parent is tr.parent:
                group_end += 1
        remaining = group_end - r_idx
        c_idx = 0
        for cell_tag in tr.find_all(['th', 'td'], recursive=False):
            if not isinstance(cell_tag, Tag):
                continue
            # Advance past occupied positions
            while grid_occupied.get((r_idx, c_idx)):
                c_idx += 1

            colspan_attr = cell_tag.get('colspan')
            try:
                colspan = max(1, int(colspan_attr)) if isinstance(colspan_attr, str) else 1
            except (ValueError, TypeError):
                colspan = 1
            rowspan_attr = cell_tag.get('rowspan')
            try:
                rowspan = int(rowspan_attr) if isinstance(rowspan_attr, str) else 1
            except (ValueError, TypeError):
                rowspan = 1
            # HTML rowspan=0 extends through the rest of the current group.
            rowspan = min(max(1, rowspan or remaining), remaining)
            width = c_idx + colspan
            if (colspan > 50 or rowspan > 50 or width > _MAX_GRID_COLUMNS
                    or width * row_count > _MAX_GRID_SLOTS
                    or (budget is not None and width * row_count > budget.remaining)):
                raise _UnsupportedSpan

            cell_text = _inline_text(cell_tag)
            is_th = cell_tag.name == 'th'

            # Mark covered positions
            for r in range(r_idx, r_idx + rowspan):
                for c in range(c_idx, c_idx + colspan):
                    if (r, c) != (r_idx, c_idx):
                        if (r, c) in grid_occupied:
                            raise _UnsupportedSpan
                        grid_occupied[(r, c)] = True

            max_col = max(max_col, c_idx + colspan)
            table_cells.append(TableCell(
                text=cell_text,
                row=r_idx,
                column=c_idx,
                row_span=rowspan,
                column_span=colspan,
                is_header=is_th,
            ))
            c_idx += colspan

    if not table_cells:
        return None

    col_count = max_col

    # Determine header_rows and header_detection
    header_rows: list[int] = []
    header_detection: str = "unknown"

    if thead_row_count > 0:
        header_rows = list(range(thead_row_count))
        header_detection = "native"
    else:
        # Repeat only a contiguous prefix of column headers. Section
        # labels and explicit row headings belong to the body, in order.
        for r, row in enumerate(all_trs):
            cells = row.find_all(["th", "td"], recursive=False)
            if not cells or any(not isinstance(c, Tag) or c.name != "th" or str(c.get("scope", "")).lower() in
                                {"row", "rowgroup"} for c in cells):
                break
            header_rows.append(r)
        if header_rows:
            header_detection = "native"

    if not header_rows:
        header_detection = "unknown"

    captions = table.find_all("caption", recursive=False)
    if len(captions) > 1:
        raise _UnsupportedSpan
    caption = captions[0] if captions else None
    return TableData(
        caption=_inline_text(caption) if isinstance(caption, Tag) else None,
        row_count=row_count,
        column_count=col_count,
        cells=table_cells,
        header_rows=header_rows,
        header_detection=header_detection,  # type: ignore[arg-type]
        span_detection="native",
        extraction_method=ExtractionMethod.HTML_NATIVE,
        page=page,
    )


def _visible_string(node: object) -> TypeGuard[NavigableString]:
    """Match the builder's text types exactly, excluding comments and markup."""
    return type(node) in (NavigableString, CData)


def _has_unowned_list_text(element: Tag) -> bool:
    """Check each node once, even for nested lists without direct items."""
    pending = [(element, False)]
    while pending:
        parent, outside = pending.pop()
        in_list = parent.name in {"ol", "ul"}
        for node in parent.children:
            if isinstance(node, Tag):
                if node.name == "li" and not in_list:
                    return True
                if node.name not in _SKIP_TAGS:
                    pending.append((node, outside or (in_list and node.name != "li")))
            elif (outside or in_list) and _visible_string(node) and node.strip():
                return True
    return False


def _list_text(text: str) -> str:
    """Preserve sign characters that would otherwise become list markers."""
    return literal_line(text)


def _list_fallback(element: Tag) -> str:
    """Preserve item boundaries without assigning ordinals to stray content."""
    return "\n".join(_list_text(str(line)) for line in _text_and_blocks(element, set(), list_lines=True))


def _list_ordinal(value: object, default: int) -> int:
    # Bound decimal conversion even when the attribute is untrusted or malformed.
    if isinstance(value, str):
        digits = value.strip(" \t\n\r\f")
        if re.fullmatch(r"[+-]?[0-9]{1,18}", digits):
            return int(digits)
    return default


def _text_and_blocks(element: Tag, block_names: set[str], *, list_lines: bool = False) -> Iterator[str | Tag]:
    """Preserve inline adjacency while keeping explicit block boundaries."""
    pending: list[object] = list(reversed(element.contents))
    parts: list[str] = []
    previous_text = False
    while pending:
        node = pending.pop()
        if _visible_string(node):
            # Removing a skipped element can leave adjacent source nodes.
            if previous_text:
                parts.append(" ")
            parts.append(str(node))
            previous_text = True
            continue
        previous_text = False
        if isinstance(node, Comment):
            continue
        if list_lines and (node is None or isinstance(node, Tag) and node.name in {"li", "ul", "ol"}):
            if text := " ".join("".join(parts).split()):
                yield text
            parts.clear()
            if isinstance(node, Tag):
                pending.append(None)
                pending.extend(reversed(node.contents))
        elif isinstance(node, str) and not isinstance(node, NavigableString):
            parts.append(node)
        elif isinstance(node, Tag) and node.name not in _SKIP_TAGS:
            if node.name in block_names and (
                block_names != {"ul", "ol"} or node.find("li", recursive=False)
            ):
                if text := " ".join("".join(parts).split()):
                    yield text
                parts.clear()
                yield node
                continue
            if node.name == "img":
                alt = node.get("alt")
                if alt != "":
                    parts.append(f" {alt or '[image]'} ")
                continue
            if node.name in {"s", "strike", "del", "ins"}:
                annotation = "inserted" if node.name == "ins" else "deleted"
                parts.append(f" [{annotation}: ")
                pending.append("] ")
            elif node.name in {"sup", "sub"}:
                parts.append("^(" if node.name == "sup" else "_(")
                pending.append(")")
            elif node.name not in _INLINE_TAGS and node.name not in {"span", "label", "code"}:
                parts.append(" ")
                pending.append(" ")
            else:
                # Crossing an inline end tag is not a skipped subtree.
                pending.append("")
            pending.extend(reversed(node.contents))
        elif isinstance(node, NavigableString):
            parts.append(" ")
    if text := " ".join("".join(parts).split()):
        yield text


def _inline_text(element: Tag) -> str:
    return " ".join(str(part) for part in _text_and_blocks(element, set()))


def _list_parts(item: Tag) -> Iterator[str | Tag]:
    return _text_and_blocks(item, {"ul", "ol"})


def _list_to_lines(element: Tag, ordered: bool, depth: int = 0, indent: str = "") -> tuple[list[str], bool]:
    if depth >= _MAX_DEPTH:
        # BeautifulSoup walks visible descendants without Python recursion.
        text = _inline_text(element)
        return ([f"{indent}{_list_text(text)}"] if text else []), True
    flattened = False
    lines = []
    items = element.find_all("li", recursive=False)
    step = -1 if ordered and element.has_attr("reversed") else 1
    ordinal = len(items) if step < 0 else 1
    if ordered:
        ordinal = _list_ordinal(element.get("start"), ordinal)
    for li in items:
        if not isinstance(li, Tag):
            continue
        if ordered:
            ordinal = _list_ordinal(li.get("value"), ordinal)
        prefix = f"{ordinal}." if ordered else "-"
        marker = prefix
        parts = list(_list_parts(li))
        # Keep a returning paragraph out of the last nested item. Without
        # blank lines Markdown readers accept it as a lazy continuation.
        returns = any(isinstance(p, Tag) for p in parts[:-1])
        # CommonMark follows the content column. Preserve the historical
        # literal layout for reversed lists that cannot render sequentially.
        literal = step < 0 and not returns
        width = 2 if literal or not 0 <= ordinal <= 999_999_999 else len(prefix) + 1
        child_indent = indent + " " * width
        # Only truncate if a nested list actually needs this much padding.
        limit_indent = len(child_indent) > _MAX_LIST_INDENT
        child_indent = child_indent[:_MAX_LIST_INDENT]
        for part in parts:
            if isinstance(part, Tag):
                nested, limited = _list_to_lines(
                    part, part.name == "ol", _MAX_DEPTH if limit_indent else depth + 1, child_indent,
                )
                flattened |= limited
                if nested and marker == prefix:
                    lines.append(f"{indent}{prefix}")
                    marker = " " * (width - 1)
                elif nested and not literal and part.name == "ol":
                    lines.append("")
                lines.extend(nested)
            else:
                if marker != prefix:
                    lines.append("")
                lines.append(f"{indent}{marker} {_list_text(part)}")
                marker = " " * (width - 1)
        ordinal += step  # Even an empty item occupies a position.
    return lines, flattened


_MAX_LIST_INDENT = 400
_MAX_DEPTH = 100  # guard against pathologically nested HTML causing RecursionError


def _dl_to_key_value_group(dl_tag: Tag, page: int | None) -> KeyValueGroup | None:
    return _compact_pairs(list(_definition_groups(dl_tag)), page)


def _compact_pairs(groups: list[list[Tag | str]], page: int | None) -> KeyValueGroup | None:
    """Only compact complete, unambiguous pairs from the same owner."""
    from ...models.key_value import KeyValueEntry, KeyValueGroup

    entries = []
    for members in groups:
        if len(members) != 2:
            return None
        term, definition = members
        if not isinstance(term, Tag) or not isinstance(definition, Tag):
            return None
        if term.name != "dt" or definition.name != "dd":
            return None
        if term.find(_STRUCTURAL_TAGS) or definition.find(_STRUCTURAL_TAGS):
            return None
        key = _inline_text(term)
        value = _inline_text(definition)
        if not key or not value:
            return None
        entries.append(KeyValueEntry(key=key, value=value, page=page, confidence="extracted"))

    if len(entries) < 1:
        return None

    return KeyValueGroup(
        entries=entries,
        extraction_method="html.definition_list",
        confidence="extracted",
        page=page,
    )

# Tags that are purely inline — never emit as standalone paragraphs
_INLINE_TAGS = {
    "a", "em", "strong", "b", "i", "u", "s", "cite", "abbr",
    "time", "mark", "sup", "sub", "small", "kbd", "var",
    "bdi", "bdo", "big", "tt", "font", "dfn", "samp", "data", "q", "wbr",
}

# All tags that carry block-level structure (used for leaf-container detection)
_BLOCK_TAGS = _STRUCTURAL_TAGS | _CONTAINER_TAGS | {"dt", "dd"}


def _has_block_children(el: Tag) -> bool:
    return any(isinstance(c, Tag) and c.name in _BLOCK_TAGS for c in el.children)


def _misnested_roles(dl: Tag) -> bool:
    """Do not manufacture term labels from the builder's unclosed roles."""
    pending = [(dl, False)]
    while pending:
        parent, in_role = pending.pop()
        for child in parent.children:
            if not isinstance(child, Tag) or child.name == "dl":
                continue
            role = child.name in {"dt", "dd"}
            if role and in_role:
                return True
            pending.append((child, in_role or role))
    return False


def _definition_groups(dl: Tag, *, grouped: bool = False) -> Iterator[list[Tag | str]]:
    """Invisible separators never own a value or break a run of definitions."""
    group: list[Tag | str] = []
    has_value = False
    for item in dl.children:
        if isinstance(item, Tag):
            if item.name in _SKIP_TAGS:
                continue
            if item.name == "div" and not grouped and item.find(["dt", "dd"], recursive=False):
                if group:
                    yield group
                    group = []
                    has_value = False
                yield from _definition_groups(item, grouped=True)
                continue
            if item.name == "dt" and has_value:
                yield group
                group = []
                has_value = False
            if item.name in {"dt", "dd"}:
                has_value |= item.name == "dd"
                group.append(item)
            elif item.name == "img":
                alt = item.get("alt")
                if alt != "":
                    group.append(alt.strip() if isinstance(alt, str) and alt.strip() else "[image]")
            elif item.contents and (any(item.stripped_strings) or item.find("img") is not None):
                group.append(item)
        elif _visible_string(item) and item.strip():
            group.append(item.strip())
    if group:
        yield group


def _walk(
    element: Tag,
    blocks: list[Block],
    assets: list[Asset],
    idx: list[int],
    depth: int = 0,
    source_path: Path | None = None,
    in_definition: bool = False,
    *, budget: _GridBudget | None = None,
) -> None:
    """
    Recursive traversal that processes direct children one at a time.
    When a structural element is handled, we do NOT descend into its children —
    preventing the double-emit bug from body.descendants.
    Container tags (div, section, article, …) are transparent: we recurse through them.
    """
    if budget is None:
        budget = _GridBudget()
    if depth > _MAX_DEPTH:
        text = _inline_text(element)
        if text:
            text = literal_line(text)
            flag = "definition_depth_limited" if in_definition else "html_depth_limited"
            blocks.append(Block(type=BlockType.PARAGRAPH, content=text, index=idx[0], metadata={flag: True}))
            idx[0] += 1
        return
    # Preserve mixed inline runs either side of a structural child.
    names = _BLOCK_TAGS - {"span", "label"}
    if not in_definition:
        names |= {"head", "title"}
        # A standalone code sample may be fenced. Inline code can be part
        # of a measurement, including the digits between its sign and unit.
        if all(isinstance(n, Tag) and n.name in names | {"code"} or
               isinstance(n, NavigableString) and not n.strip() for n in element.contents):
            names.add("code")
    # Preserve short labels and units on either side of values. An
    # isolated layout wrapper after a definition group can still be noise.
    grouped = sum(
        (isinstance(n, Tag) and n.name in _BLOCK_TAGS and n.name != "dl")
        or (_visible_string(n) and bool(str(n).strip()))
        for n in element.contents
    ) > 1
    children = _text_and_blocks(element, names)
    for child in children:
        if isinstance(child, NavigableString):
            continue
        if isinstance(child, str):
            blocks.append(Block(type=BlockType.PARAGRAPH, content=literal_line(child), index=idx[0]))
            idx[0] += 1
            continue
        if not isinstance(child, Tag):
            continue

        tag = (child.name or "").lower()

        if tag in _SKIP_TAGS or tag in {"head", "title"}:
            continue

        # ── Headings ───────────────────────────────────────────────────────────
        if tag in _HEADING_TAGS:
            text = escape_tag_openers(_inline_text(child))
            if text:
                blocks.append(Block(
                    type=BlockType.HEADING,
                    content=text,
                    level=_HEADING_TAGS[tag],
                    index=idx[0],
                ))
                idx[0] += 1

        # ── Paragraphs ─────────────────────────────────────────────────────────
        elif tag == "p":
            text = literal_line(_inline_text(child))
            if text:
                blocks.append(Block(
                    type=BlockType.PARAGRAPH,
                    content=text,
                    index=idx[0],
                ))
                idx[0] += 1

        # ── Code / pre ─────────────────────────────────────────────────────────
        elif tag == "pre":
            code = child.find("code")
            source = code or child
            text = source.get_text()
            lang = None
            if code and isinstance(code, Tag):
                raw_classes: list | str = code.get("class") or []
                classes = raw_classes if isinstance(raw_classes, list) else [str(raw_classes)]
                for cls in classes:
                    if isinstance(cls, str) and cls.startswith("language-"):
                        lang = cls.replace("language-", "")
                        break
            if text.strip():
                blocks.append(Block(
                    type=BlockType.CODE_BLOCK,
                    content=text,
                    language=lang,
                    index=idx[0],
                ))
                idx[0] += 1

        elif tag == "code" and (child.parent and child.parent.name != "pre"):
            text = child.get_text()
            if text.strip():
                blocks.append(Block(
                    type=BlockType.CODE_BLOCK,
                    content=text,
                    index=idx[0],
                ))
                idx[0] += 1

        # ── Tables ─────────────────────────────────────────────────────────────
        elif tag == "table":
            try:
                table_data = _html_table_to_tabledata(child, budget=budget)
            except _UnsupportedSpan:
                table_data = None
            if table_data is None:
                text = literal_line(_inline_text(child))
                if text:
                    blocks.append(Block(
                        type=BlockType.PARAGRAPH, content=text,
                        index=idx[0], metadata={"table_span_fallback": True},
                    ))
                    idx[0] += 1
                continue
            budget.remaining -= table_data.row_count * table_data.column_count
            blocks.append(Block.from_table(table_data, index=idx[0]))
            idx[0] += 1

        # ── Lists ──────────────────────────────────────────────────────────────
        elif tag in ("ul", "ol"):
            if _has_unowned_list_text(child):
                text = _list_fallback(child)
                if text:
                    blocks.append(Block(type=BlockType.PARAGRAPH, content=text, index=idx[0],
                                        metadata={"list_text_fallback": True}))
                    idx[0] += 1
                continue
            lines, flattened = _list_to_lines(child, ordered=(tag == "ol"))
            literal_only = (
                (tag == "ol" and len(lines) < len(child.find_all("li", recursive=False)))
                or child.has_attr("reversed") or child.has_attr("type")
                or child.find(["ol", "ul"]) is not None or child.find("li", value=True) is not None
                or any(re.match(
                    r"^(?:-\d+\.|\d{10,}\.|(?:-|\d+\.)\s+(?:\\|\d{1,9}\\[.)]))",
                    line,
                ) for line in lines)
            )
            if lines:
                blocks.append(Block(
                    type=BlockType.LIST,
                    content="\n".join(lines),
                    metadata={
                        **({"list_depth_limited": True} if flattened else {}),
                        **({"literal_list_markers": True} if literal_only else {}),
                    },
                    index=idx[0],
                ))
                idx[0] += 1

        # ── Blockquotes / Admonitions ──────────────────────────────────────────
        elif tag == "blockquote":
            text = literal_line(_inline_text(child))
            if text:
                # Detect admonition by CSS class (MkDocs, Sphinx, Python-Markdown)
                css: list[str] = []
                _cls = child.get("class")
                if isinstance(_cls, str):
                    css = _cls.split()
                elif _cls:
                    css = list(_cls)
                admonition_type: str | None = None
                for cls in css:
                    if cls.lower() in _ADMONITION_CLASSES and cls.lower() != "admonition":
                        admonition_type = cls.lower()
                        break
                # Detect admonition by GitHub/Obsidian [!TYPE] first-paragraph pattern
                if admonition_type is None:
                    first_p = child.find("p")
                    first_text = (first_p.get_text(strip=True) if first_p else "").strip()
                    m = _GH_ADMONITION_RE.match(first_text)
                    if m:
                        admonition_type = m.group(1).lower()
                if admonition_type is not None:
                    blocks.append(Block(
                        type=BlockType.ADMONITION,
                        content=text,
                        index=idx[0],
                        metadata={"admonition_type": admonition_type},
                    ))
                else:
                    blocks.append(Block(
                        type=BlockType.BLOCKQUOTE,
                        content=text,
                        index=idx[0],
                    ))
                idx[0] += 1

        # ── Images ─────────────────────────────────────────────────────────────
        elif tag == "img":
            _src_raw = child.get("src", "")
            _alt_raw = child.get("alt")
            src = _src_raw if isinstance(_src_raw, str) else ""
            alt = single_line(_alt_raw) if isinstance(_alt_raw, str) else None
            if in_definition:
                if alt == "":
                    continue
                # A flattened definition cannot carry an asset reference.
                blocks.append(Block(type=BlockType.PARAGRAPH, content=alt or "[image]", index=idx[0]))
                idx[0] += 1
            elif src or alt:
                asset_id = f"img_{idx[0]}"
                img_bytes = None
                if len(assets) < _MAX_IMAGE_ATTEMPTS:
                    used = sum(len(a.image_bytes or b"") for a in assets)
                    img_bytes = _extract_image_bytes(src, source_path, remaining=_MAX_DOCUMENT_IMAGE_BYTES - used)
                if img_bytes and not _raster_signature(img_bytes):
                    img_bytes = None
                if src.lstrip()[:5].lower() == "data:":
                    src = "[embedded image]"
                else:
                    src = single_line(src)
                assets.append(Asset(
                    id=asset_id,
                    type="image",
                    alt_text=alt,
                    image_bytes=img_bytes,
                    metadata={"src": src},
                ))
                blocks.append(Block(
                    type=BlockType.IMAGE,
                    content=alt or src,
                    index=idx[0],
                    metadata={"asset_id": asset_id, "src": src},
                ))
                idx[0] += 1

        # ── Horizontal rule → page break ───────────────────────────────────────
        elif tag == "hr":
            blocks.append(Block(type=BlockType.PAGE_BREAK, content="", index=idx[0]))
            idx[0] += 1

        # ── Definition lists → KeyValueGroup ───────────────────────────────────
        elif tag == "dl":
            if _misnested_roles(child):
                text = literal_line(_inline_text(child))
                if text:
                    blocks.append(Block(type=BlockType.PARAGRAPH, content=text,
                                        index=idx[0], metadata={"definition_group": True}))
                    idx[0] += 1
                continue
            groups = list(_definition_groups(child))
            group = _compact_pairs(groups, page=None)
            if group is not None and len(group.entries) >= 1:
                kv_block = Block.from_key_value_group(
                    group,
                    page=None,
                    index=idx[0],
                    confidence=ExtractionConfidence.EXTRACTED,
                )
                blocks.append(kv_block)
                idx[0] += 1
            else:
                # A single retrieval unit keeps shared terms together with
                # their values even when the group exceeds the token target.
                for members in groups:
                    lines = []
                    flags = {"definition_group": True}
                    for member in members:
                        fragments: list[Block] = []
                        role = "Content"
                        if isinstance(member, Tag):
                            _walk(member, fragments, assets, [0], depth + 1, source_path, in_definition=True, budget=budget)
                            role = {"dt": "Term", "dd": "Definition"}.get(member.name, "Content")
                            text = " ".join(b.content for b in fragments if b.content)
                        else:
                            text = member
                        # A source newline must not manufacture a role or continue a list.
                        text = " ".join(text.splitlines()).strip()
                        if text == "[empty]" or text.startswith("Literal - "):
                            text = "Literal - " + text
                        if text or role != "Content":
                            lines.append(f"{role} - {escape_tag_openers(text) or '[empty]'}")
                        for fragment in fragments:
                            flags.update({k: True for k, v in fragment.metadata.items() if v is True})
                    if not lines:
                        continue
                    blocks.append(Block(type=BlockType.PARAGRAPH, content="\n".join(lines),
                                        index=idx[0], metadata=flags))
                    idx[0] += 1

        # ── Container — transparent, recurse ───────────────────────────────────
        elif tag in _CONTAINER_TAGS or tag not in _STRUCTURAL_TAGS:
            if tag in _INLINE_TAGS:
                continue
            definition = in_definition or tag in {"dt", "dd"}
            if definition or _has_block_children(child):
                _walk(child, blocks, assets, idx, depth + 1, source_path, in_definition=definition, budget=budget)
            else:
                # Leaf container: only text + inline tags — emit full text directly
                text = literal_line(_inline_text(child))
                if text and (grouped or len(text) > 15 or any(c.isnumeric() for c in text)):
                    blocks.append(Block(
                        type=BlockType.PARAGRAPH,
                        content=text,
                        index=idx[0],
                    ))
                    idx[0] += 1


def _report_html_fallbacks(ctx: CompilationContext, blocks: list[Block], parser_name: str) -> None:
    """Report shared traversal losses in the originating parser's context."""
    for flag, code, message in (
        ("html_depth_limited", "W_HTML_DEPTH",
         "Deeply nested content was reduced to text without inferred structure."),
        ("definition_group", "W_HTML_DEFINITION_GROUP",
         "Definition text may lose roles or layout, including when optional end tags are omitted."),
        ("list_text_fallback", "W_HTML_LIST_TEXT",
         "List boundaries were uncertain, possibly from omitted end tags. Text was retained without numbering."),
        ("literal_list_markers", "W_HTML_LIST_RENDERING",
         "Literal list markers may render with different numbering, nesting or continuation ownership."),
    ):
        if any(b.metadata.get(flag) for b in blocks):
            ctx.warn(code=code, message=message, source=ctx.source,
                     metadata={"parser": parser_name, "warning_maturity": "candidate"})
    if any(b.metadata.get("table_span_fallback") for b in blocks):
        ctx.warn(
            code="W_HTML_TABLE_SPAN",
            message="A table had unsupported rows, conflicting spans or exceeded grid limits. "
                    "Only text was retained. Omitted end tags can cause this. Cell relationships are unavailable.",
            source=ctx.source,
            metadata={"parser": parser_name, "warning_maturity": "candidate"},
        )
    if any(b.metadata.get("definition_depth_limited") for b in blocks):
        ctx.warn(
            code="W_HTML_DEFINITION_DEPTH",
            message="Deeply nested definition content was reduced to text. Inner structure may be lost.",
            source=ctx.source,
            metadata={"parser": parser_name, "warning_maturity": "candidate"},
        )
    if any(b.metadata.get("list_depth_limited") for b in blocks):
        ctx.warn(
            code="W_HTML_LIST_DEPTH",
            message=(
                f"List nesting beyond {_MAX_DEPTH} levels or {_MAX_LIST_INDENT} columns was reduced to text. "
                "Deeper numbering and hierarchy may be lost."
            ),
            source=ctx.source,
            metadata={"parser": parser_name, "depth_limit": _MAX_DEPTH, "warning_maturity": "candidate"},
        )


class HTMLParser(ParserPlugin):
    name = "html_parser"
    supported_types = ["html", "htm"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        path = Path(ctx.source)
        html = _read_file(path)
        soup = BeautifulSoup(html, "html.parser")

        # Inert template subtrees must not supply a document title or assets.
        for tag in soup.find_all(_SKIP_TAGS):
            tag.decompose()

        title: str | None = None
        title_tag = soup.find("title")
        if title_tag:
            title = title_tag.get_text(strip=True)

        # Remove navigation/boilerplate elements identified by CSS class rather than tag name
        for tag in soup.find_all(True, class_=_SKIP_CLASSES):
            tag.decompose()

        blocks: list[Block] = []
        assets: list[Asset] = []
        idx = [0]

        _body = soup.find("body") or soup
        body: Tag = _body if isinstance(_body, Tag) else soup
        _walk(body, blocks, assets, idx, source_path=None if ctx.safe_mode or ctx.remote_source else path)
        _report_html_fallbacks(ctx, blocks, self.name)

        doc = Document(
            source=str(path),
            file_type="html",
            title=title,
            pages=1,
            blocks=blocks,
            assets=assets,
        )
        doc.compute_id()
        ctx.document = doc
        return ctx


register_parser("html", HTMLParser)
register_parser("htm", HTMLParser)
