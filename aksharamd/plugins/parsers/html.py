from __future__ import annotations

import base64 as _b64
import re
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import chardet
from bs4 import BeautifulSoup, CData, NavigableString, Tag

from ...context import CompilationContext
from ...models.asset import Asset
from ...models.block import Block, BlockType, ExtractionConfidence
from ...models.document import Document
from ...models.table import ExtractionMethod, TableCell, TableData
from ..base import ParserPlugin
from ..registry import register_parser

if TYPE_CHECKING:
    from ...models.key_value import KeyValueGroup

_MAX_LOCAL_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB cap for local images


def _extract_image_bytes(src: str, source_path: Path | None) -> bytes | None:
    if not src:
        return None
    if src.startswith("data:"):
        try:
            header, encoded = src.split(",", 1)
            mime = header.split(";")[0].replace("data:", "").lower()
            if not mime.startswith("image/") or mime in ("image/svg+xml",):
                return None
            # Add padding in case it's missing
            encoded += "=" * (-len(encoded) % 4)
            return _b64.b64decode(encoded)
        except Exception:
            return None
    if src.startswith(("http://", "https://")):
        return None  # don't fetch remote URLs — keeps MCP server lightweight
    if source_path is not None:
        try:
            safe_root = source_path.parent.resolve()
            img_path = (safe_root / src).resolve()
            # Guard against path traversal via symlinks or ../.. sequences
            if not img_path.is_relative_to(safe_root):
                return None
            if img_path.exists() and img_path.is_file():
                data = img_path.read_bytes()
                return data if len(data) <= _MAX_LOCAL_IMAGE_BYTES else None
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


class _UnsupportedSpan(ValueError):
    """A bounded, non-overlapping grid cannot represent the source cells."""


def _html_table_to_tabledata(table: Tag, page: int | None = None) -> TableData | None:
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
    if any(row.parent is not table and (
        row.parent is None or row.parent.name not in sections or row.parent.parent is not table
    ) for row in table.find_all("tr") if row.find_parent("table") is table):
        raise _UnsupportedSpan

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
                    or width * row_count > _MAX_GRID_SLOTS):
                raise _UnsupportedSpan

            cell_text = cell_tag.get_text(separator=' ', strip=True)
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
        # Detect rows where ALL cells are <th>
        row_cells: dict[int, list[TableCell]] = {}
        for cell in table_cells:
            row_cells.setdefault(cell.row, []).append(cell)
        for r, rcells in sorted(row_cells.items()):
            if rcells and all(c.is_header for c in rcells):
                header_rows.append(r)
        if header_rows:
            header_detection = "native"

    if not header_rows:
        header_detection = "unknown"

    return TableData(
        row_count=row_count,
        column_count=col_count,
        cells=table_cells,
        header_rows=header_rows,
        header_detection=header_detection,  # type: ignore[arg-type]
        span_detection="native",
        extraction_method=ExtractionMethod.HTML_NATIVE,
        page=page,
    )


def _has_unowned_list_text(element: Tag) -> bool:
    for node in element.children:
        if isinstance(node, Tag):
            if node.name != "li" and node.get_text(strip=True):
                return True
        elif isinstance(node, NavigableString) and type(node) in (NavigableString, CData) and node.strip():
            return True
    return False


def _list_ordinal(value: object, default: int) -> int:
    # Bound decimal conversion even when the attribute is untrusted or malformed.
    if isinstance(value, str):
        digits = value.strip(" \t\n\r\f")
        if re.fullmatch(r"[+-]?[0-9]{1,18}", digits):
            return int(digits)
    return default


def _text_and_blocks(element: Tag, block_names: set[str]) -> Iterator[str | Tag]:
    """Keep adjacent text together on each side of a nested block."""
    parts: list[str] = []
    for child in element.children:
        if isinstance(child, Tag) and child.name in block_names:
            if parts:
                yield " ".join(parts)
                parts.clear()
            yield child
            continue
        if isinstance(child, Tag):
            text = child.get_text(separator=" ", strip=True)
        elif isinstance(child, NavigableString) and type(child) in (NavigableString, CData):
            text = child.strip()
        else:
            continue
        if text:
            parts.append(text)
    if parts:
        yield " ".join(parts)


def _list_parts(item: Tag) -> Iterator[str | Tag]:
    """Walk through wrappers, leaving each nested list to its own renderer."""
    pending = list(reversed(item.contents))
    words: list[str] = []
    while pending:
        child = pending.pop()
        if isinstance(child, Tag):
            if child.name in {"ul", "ol"} and child.find("li", recursive=False):
                if words:
                    yield " ".join(words)
                    words.clear()
                yield child
            elif child.name not in {"template", "script", "style"}:
                pending.extend(reversed(child.contents))
        elif isinstance(child, NavigableString) and type(child) in (NavigableString, CData):
            # Match BeautifulSoup's visible strings, excluding comments and markup.
            if text := child.strip():
                words.append(text)
    if words:
        yield " ".join(words)


def _list_to_lines(element: Tag, ordered: bool, depth: int = 0, indent: str = "") -> tuple[list[str], bool]:
    if depth >= _MAX_DEPTH:
        # BeautifulSoup walks visible descendants without Python recursion.
        text = element.get_text(separator=" ", strip=True)
        return ([f"{'  ' * depth}{text}"] if text else []), True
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
        child_indent = indent + " " * (len(prefix) + 1 if returns else 2)
        for part in parts:
            if isinstance(part, Tag):
                nested, limited = _list_to_lines(part, part.name == "ol", depth + 1, child_indent)
                flattened |= limited
                if nested and marker == prefix:
                    lines.append(f"{indent}{prefix}")
                    marker = " " * len(prefix)
                elif nested and returns and part.name == "ol":
                    lines.append("")
                lines.extend(nested)
            else:
                if marker != prefix:
                    lines.append("")
                lines.append(f"{indent}{marker} {part}")
                marker = " " * len(prefix)
        ordinal += step  # Even an empty item occupies a position.
    return lines, flattened


_MAX_DEPTH = 100  # guard against pathologically nested HTML causing RecursionError


def _dl_to_key_value_group(dl_tag: Tag, page: int | None) -> KeyValueGroup | None:
    """Parse a <dl> element into a KeyValueGroup. Returns None if insufficient entries."""
    from ...models.key_value import KeyValueEntry, KeyValueGroup

    # A flat key/value list cannot represent shared definitions. Let the
    # normal walker retain each term and value once in source order.
    members = [child for child in dl_tag.children if isinstance(child, Tag)]
    if members and all(child.name == "div" for child in members):
        pairs = [[t for t in child.children if isinstance(t, Tag)] for child in members]
        if any([t.name for t in pair] != ["dt", "dd"] for pair in pairs):
            return None
        members = [t for pair in pairs for t in pair]
    tags = [child.name for child in members]
    if tags != ["dt", "dd"] * (len(tags) // 2):
        return None

    entries = []
    current_key: str | None = None

    for child in members:
        tag = (child.name or "").lower()
        if tag == "dt":
            current_key = child.get_text(separator=" ", strip=True)
        elif tag == "dd" and current_key is not None:
            value = child.get_text(separator=" ", strip=True)
            # A native definition remains associated with its term regardless of length.
            if not current_key or not value:
                return None
            entries.append(KeyValueEntry(
                key=current_key,
                value=value,
                page=page,
                confidence="extracted",
            ))
            current_key = None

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
}

# All tags that carry block-level structure (used for leaf-container detection)
_BLOCK_TAGS = _STRUCTURAL_TAGS | _CONTAINER_TAGS | {"dt", "dd"}


def _has_block_children(el: Tag) -> bool:
    return any(isinstance(c, Tag) and c.name in _BLOCK_TAGS for c in el.children)


def _definition_groups(dl: Tag) -> Iterator[list[Tag]]:
    """Keep a run of terms with all following definitions, respecting div boundaries."""
    group: list[Tag] = []
    for item in dl.children:
        if not isinstance(item, Tag):
            continue
        if item.name == "div":
            if group:
                yield group
                group = []
            children = [c for c in item.children if isinstance(c, Tag)]
            if children and all(c.name in {"dt", "dd"} for c in children):
                yield children
            elif item.get_text(strip=True):
                yield [item]
            continue
        if group and item.name != "dd" and group[-1].name != "dt":
            yield group
            group = []
        group.append(item)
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
) -> None:
    """
    Recursive traversal that processes direct children one at a time.
    When a structural element is handled, we do NOT descend into its children —
    preventing the double-emit bug from body.descendants.
    Container tags (div, section, article, …) are transparent: we recurse through them.
    """
    if depth > _MAX_DEPTH:
        if in_definition:
            text = element.get_text(separator=" ", strip=True)
            if text:
                blocks.append(Block(
                    type=BlockType.PARAGRAPH, content=text, index=idx[0],
                    metadata={"definition_depth_limited": True},
                ))
                idx[0] += 1
        return
    # Shared and incomplete definitions can mix inline runs and blocks.
    children = (
        _text_and_blocks(element, _BLOCK_TAGS - {"span", "label"})
        if in_definition else element.children
    )
    for child in children:
        if isinstance(child, NavigableString):
            continue
        if isinstance(child, str):
            blocks.append(Block(type=BlockType.PARAGRAPH, content=child, index=idx[0]))
            idx[0] += 1
            continue
        if not isinstance(child, Tag):
            continue

        tag = (child.name or "").lower()

        if tag in _SKIP_TAGS:
            continue

        # ── Headings ───────────────────────────────────────────────────────────
        if tag in _HEADING_TAGS:
            text = child.get_text(strip=True)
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
            text = child.get_text(separator=" ", strip=True)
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
                table_data = _html_table_to_tabledata(child)
            except _UnsupportedSpan:
                table_data = None
            if table_data is None:
                text = child.get_text(separator=" ", strip=True)
                if text:
                    blocks.append(Block(
                        type=BlockType.PARAGRAPH, content=text,
                        index=idx[0], metadata={"table_span_fallback": True},
                    ))
                    idx[0] += 1
                continue
            blocks.append(Block.from_table(table_data, index=idx[0]))
            idx[0] += 1

        # ── Lists ──────────────────────────────────────────────────────────────
        elif tag in ("ul", "ol"):
            if _has_unowned_list_text(child) or any(
                _has_unowned_list_text(sub) for sub in child.find_all(["ol", "ul"]) if isinstance(sub, Tag)
            ):
                text = child.get_text(separator=" ", strip=True)
                if text:
                    blocks.append(Block(type=BlockType.PARAGRAPH, content=text, index=idx[0],
                                        metadata={"list_text_fallback": True}))
                    idx[0] += 1
                continue
            lines, flattened = _list_to_lines(child, ordered=(tag == "ol"))
            literal_only = (child.has_attr("reversed") or child.find(["ol", "ul"]) is not None
                            or child.find("li", value=True) is not None
                            or any(re.match(r"^\s*(?:-|[+-]?\d+\.)\s+[-+*]\s", line) for line in lines))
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
            text = child.get_text(separator=" ", strip=True)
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
            _alt_raw = child.get("alt", "")
            src: str = _src_raw if isinstance(_src_raw, str) else ""
            alt: str | None = _alt_raw if isinstance(_alt_raw, str) else None
            if src or alt:
                asset_id = f"definition_img_{len(assets)}" if in_definition else f"img_{idx[0]}"
                img_bytes = _extract_image_bytes(src, source_path)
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
            group = _dl_to_key_value_group(child, page=None)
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
                for members in _definition_groups(child):
                    lines = []
                    flags = {"definition_group": True}
                    for member in members:
                        fragments: list[Block] = []
                        _walk(member, fragments, assets, [0], depth + 1, source_path, in_definition=True)
                        role = {"dt": "Term", "dd": "Definition"}.get(member.name, "Content")
                        text = " ".join(b.content for b in fragments if b.content) or "[empty]"
                        lines.append(f"{role} - {text}")
                        for fragment in fragments:
                            flags.update({k: True for k, v in fragment.metadata.items() if v is True})
                    blocks.append(Block(type=BlockType.PARAGRAPH, content="\n".join(lines),
                                        index=idx[0], metadata=flags))
                    idx[0] += 1

        # ── Container — transparent, recurse ───────────────────────────────────
        elif tag in _CONTAINER_TAGS or tag not in _STRUCTURAL_TAGS:
            if tag in _INLINE_TAGS:
                continue
            definition = in_definition or tag in {"dt", "dd"}
            if definition or _has_block_children(child):
                _walk(child, blocks, assets, idx, depth + 1, source_path, in_definition=definition)
            else:
                # Leaf container: only text + inline tags — emit full text directly
                text = child.get_text(separator=" ", strip=True)
                if text and len(text) > 15:
                    blocks.append(Block(
                        type=BlockType.PARAGRAPH,
                        content=text,
                        index=idx[0],
                    ))
                    idx[0] += 1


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
        _walk(body, blocks, assets, idx, source_path=path)
        for flag, code, message in (
            ("definition_group", "W_HTML_DEFINITION_GROUP",
             "Complex definitions use labeled text. Inner formatting may be lost."),
            ("list_text_fallback", "W_HTML_LIST_TEXT",
             "List content outside items was retained as text without inferred numbering."),
            ("literal_list_markers", "W_HTML_LIST_RENDERING",
             "Literal list markers may render with different numbering, nesting or continuation ownership."),
        ):
            if any(b.metadata.get(flag) for b in blocks):
                ctx.warn(code=code, message=message, source=str(path),
                         metadata={"parser": self.name, "warning_maturity": "candidate"})
        if any(b.metadata.get("table_span_fallback") for b in blocks):
            ctx.warn(
                code="W_HTML_TABLE_SPAN",
                message="A table had unsupported rows, conflicting spans or exceeded grid limits. "
                        "Only text was retained. Cell relationships are unavailable.",
                source=str(path),
                metadata={"parser": self.name, "warning_maturity": "candidate"},
            )
        if any(b.metadata.get("definition_depth_limited") for b in blocks):
            ctx.warn(
                code="W_HTML_DEFINITION_DEPTH",
                message="Deeply nested definition content was reduced to text. Inner structure may be lost.",
                source=str(path),
                metadata={"parser": self.name, "warning_maturity": "candidate"},
            )
        if any(b.metadata.get("list_depth_limited") for b in blocks):
            ctx.warn(
                code="W_HTML_LIST_DEPTH",
                message=(
                    f"List nesting beyond {_MAX_DEPTH} levels was reduced to text. "
                    "Deeper numbering and hierarchy may be lost."
                ),
                source=str(path),
                metadata={"parser": self.name, "depth_limit": _MAX_DEPTH, "warning_maturity": "candidate"},
            )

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
