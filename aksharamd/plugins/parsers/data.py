from __future__ import annotations

import json as _json

try:
    import defusedxml.ElementTree as ET
except ImportError:  # pragma: no cover
    import warnings
    warnings.warn(
        "defusedxml not installed; XML parsing may be vulnerable to XXE injection. "
        "Install with: pip install defusedxml",
        stacklevel=1,
    )
    import xml.etree.ElementTree as ET  # type: ignore[assignment]
from pathlib import Path

from ...context import CompilationContext
from ...models.block import Block, BlockType
from ...models.document import Document
from ..base import ParserPlugin
from ..registry import register_parser

_MAX_JSON_CHARS = 40_000   # cap raw JSON shown as code block
_MAX_FEED_ITEMS = 50
_MAX_FEED_SUMMARY_CHARS = 2_000


# ── JSON / JSONL ──────────────────────────────────────────────────────────────

def _summarise_json(obj, depth: int = 0, max_depth: int = 3) -> list[str]:
    """Return human-readable lines describing a JSON structure."""
    lines = []
    if depth > max_depth:
        return ["..."]
    if isinstance(obj, dict):
        for k, v in list(obj.items())[:20]:
            if isinstance(v, (dict, list)):
                lines.append(f"{'  '*depth}**{k}** ({type(v).__name__}, {len(v)} items)")
                lines.extend(_summarise_json(v, depth + 1, max_depth))
            else:
                val = str(v)[:120]
                lines.append(f"{'  '*depth}**{k}**: {val}")
    elif isinstance(obj, list):
        lines.append(f"{'  '*depth}[{len(obj)} items]")
        for item in obj[:3]:
            lines.extend(_summarise_json(item, depth + 1, max_depth))
        if len(obj) > 3:
            lines.append(f"{'  '*depth}... {len(obj)-3} more")
    else:
        lines.append(f"{'  '*depth}{str(obj)[:120]}")
    return lines


_JSONL_PARAGRAPH_LIMIT = 50
_JSONL_SAMPLE_LIMIT = 10


def _warn_preview_limit(
    ctx: CompilationContext, parser: str, source_format: str, *,
    available: int = 0, record_limit: int = 0,
    characters: int = 0, character_basis: str = "decoded_source",
) -> None:
    details = []
    metadata: dict[str, object] = {
        "parser": parser, "source_format": source_format, "warning_maturity": "candidate",
    }
    if available > record_limit:
        details.append(f"Preview limited to the first {record_limit} of {available} available records.")
        metadata.update(
            record_limit=record_limit, available_record_count=available,
            omitted_record_count=available - record_limit,
        )
    if characters > _MAX_JSON_CHARS:
        label = "Serialized sample" if character_basis == "serialized_sample" else "Decoded JSON source preview"
        details.append(f"{label} clipped to {_MAX_JSON_CHARS} of {characters} characters.")
        metadata.update(
            character_basis=character_basis, character_limit=_MAX_JSON_CHARS,
            original_character_count=characters, omitted_character_count=characters - _MAX_JSON_CHARS,
        )
    if details:
        ctx.warn(code="W_PREVIEW_LIMIT", message=" ".join(details), source=str(ctx.source), metadata=metadata)


class JsonParser(ParserPlugin):
    name = "json_parser"
    supported_types = ["json"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        import chardet

        path = Path(ctx.source)
        raw = path.read_bytes()
        enc = chardet.detect(raw).get("encoding") or "utf-8"
        text = raw.decode(enc, errors="replace")

        blocks: list[Block] = [
            Block(type=BlockType.METADATA,
                  content=f"File: {path.name} | Size: {len(raw):,} bytes",
                  index=0),
        ]

        try:
            obj = _json.loads(text)
            summary_lines = _summarise_json(obj)
            blocks.append(Block(
                type=BlockType.PARAGRAPH,
                content="\n".join(summary_lines[:200]),
                index=1,
            ))
            # Also include raw (truncated) for small files
            if len(text) <= _MAX_JSON_CHARS:
                blocks.append(Block(
                    type=BlockType.CODE_BLOCK,
                    content=text[:_MAX_JSON_CHARS],
                    language="json",
                    index=2,
                ))
            else:
                _warn_preview_limit(ctx, self.name, "json", characters=len(text))
                blocks.append(Block(
                    type=BlockType.CODE_BLOCK,
                    content=text[:_MAX_JSON_CHARS] + "\n... (truncated)",
                    language="json",
                    index=2,
                ))
        except _json.JSONDecodeError as exc:
            # Strict JSON parse failed. Preserve the raw text as a CODE_BLOCK
            # so downstream consumers keep the recoverable content, and emit
            # W_PARSE_FALLBACK so the fallback is visible (Phase 1: detection
            # only, penalty=0; see #41-A / #41 / docs/readiness-score.md).
            #
            # Count decoded characters in the same string we slice for recovery.
            # Never include source excerpts or decoder messages in diagnostics.
            message = "Strict JSON parse failed; content preserved as raw text."
            metadata: dict[str, object] = {
                "parser": self.name,
                "source_format": "json",
                "exception_class": type(exc).__name__,
                "error_location": f"line {exc.lineno} col {exc.colno}",
                "warning_maturity": "candidate",
            }
            if len(text) > _MAX_JSON_CHARS:
                omitted = len(text) - _MAX_JSON_CHARS
                message = (
                    f"Strict JSON parse failed. Raw text truncated at the limit of {_MAX_JSON_CHARS} "
                    f"decoded characters (original {len(text)}, omitted {omitted})."
                )
                metadata.update(
                    truncated=True,
                    decoded_character_limit=_MAX_JSON_CHARS,
                    original_character_count=len(text),
                    omitted_character_count=omitted,
                )
            ctx.warn(
                code="W_PARSE_FALLBACK",
                message=message,
                source=str(path),
                metadata=metadata,
            )
            blocks.append(Block(type=BlockType.CODE_BLOCK, content=text[:_MAX_JSON_CHARS], language="json", index=1))

        ctx.document = Document(
            source=str(path), file_type="json", title=path.stem,
            pages=1, blocks=blocks,
        ).compute_id()
        return ctx


class JsonlParser(ParserPlugin):
    name = "jsonl_parser"
    supported_types = ["jsonl", "ndjson"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        import chardet

        path = Path(ctx.source)
        raw = path.read_bytes()
        enc = chardet.detect(raw).get("encoding") or "utf-8"
        lines = raw.decode(enc, errors="replace").splitlines()

        parsed_lines = []
        plain_lines: list[str] = []
        json_errors = 0
        first_failure_line: int | None = None
        first_failure_class: str | None = None
        for line_no, line in enumerate(lines, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                parsed_lines.append(_json.loads(line))
            except _json.JSONDecodeError as exc:
                json_errors += 1
                plain_lines.append(line)
                if first_failure_line is None:
                    first_failure_line = line_no
                    first_failure_class = type(exc).__name__

        # If every non-empty record failed strict parse, treat the file as
        # plain-text-per-line AND emit W_PARSE_FALLBACK so the fallback is
        # visible (Phase 1: detection only, penalty=0; see #41-A).
        all_plain = len(parsed_lines) == 0 and plain_lines
        source_format = "ndjson" if path.suffix.lower() == ".ndjson" else "jsonl"
        if all_plain:
            parsed_lines = plain_lines
            # Never include the failing record text in metadata — only the
            # exception class and counts. Location is the outer file line so
            # the source snippet is not embedded.
            ctx.warn(
                code="W_PARSE_FALLBACK",
                message=(
                    "Strict JSONL parse failed on every non-empty record; "
                    + (
                        f"preview limited to the first {_JSONL_PARAGRAPH_LIMIT} non-empty lines."
                        if len(plain_lines) > _JSONL_PARAGRAPH_LIMIT
                        else "content preserved as raw text-per-line."
                    )
                ),
                source=str(path),
                metadata={
                    "parser": self.name,
                    "source_format": path.suffix.lstrip(".").lower() or "jsonl",
                    "exception_class": first_failure_class or "JSONDecodeError",
                    "error_location": (
                        f"file line {first_failure_line}"
                        if first_failure_line is not None
                        else "unknown"
                    ),
                    "record_total": len(plain_lines),
                    "failed_record_count": json_errors,
                    "warning_maturity": "candidate",
                },
            )

        elif json_errors:
            total = len(parsed_lines) + json_errors
            ctx.warn(
                code="W_PARSE_PARTIAL",
                message=(
                    f"Skipped {json_errors} of {total} non-empty JSON Lines records "
                    f"that failed to parse. First failure at file line {first_failure_line}."
                ),
                source=str(path),
                metadata={
                    "parser": self.name,
                    "source_format": source_format,
                    "exception_class": first_failure_class,
                    "error_location": f"file line {first_failure_line}",
                    "record_total": total,
                    "failed_record_count": json_errors,
                    "warning_maturity": "candidate",
                },
            )

        blocks: list[Block] = [
            Block(type=BlockType.METADATA,
                  content=f"File: {path.name} | Records: {len(parsed_lines)}",
                  index=0),
        ]

        if parsed_lines:
            first = parsed_lines[0]
            if all_plain or isinstance(first, str):
                # Plain-text records — emit as paragraphs (up to 50)
                _warn_preview_limit(
                    ctx, self.name, source_format,
                    available=len(parsed_lines), record_limit=_JSONL_PARAGRAPH_LIMIT,
                )
                for i, record in enumerate(parsed_lines[:_JSONL_PARAGRAPH_LIMIT]):
                    text = record.strip() if isinstance(record, str) else str(record)
                    if text:
                        blocks.append(Block(type=BlockType.PARAGRAPH, content=text, index=i + 1))
            else:
                # Structured JSON — show schema + sample code block
                if isinstance(first, dict):
                    schema = "Keys: " + ", ".join(f"`{k}`" for k in list(first.keys())[:30])
                    blocks.append(Block(type=BlockType.PARAGRAPH, content=schema, index=1))
                sample = _json.dumps(parsed_lines[:_JSONL_SAMPLE_LIMIT], indent=2)
                _warn_preview_limit(
                    ctx, self.name, source_format,
                    available=len(parsed_lines), record_limit=_JSONL_SAMPLE_LIMIT,
                    characters=len(sample), character_basis="serialized_sample",
                )
                blocks.append(Block(
                    type=BlockType.CODE_BLOCK,
                    content=sample[:_MAX_JSON_CHARS],
                    language="json",
                    index=2,
                ))

        ctx.document = Document(
            source=str(path), file_type="jsonl", title=path.stem,
            pages=1, blocks=blocks,
            metadata={"records": len(parsed_lines)},
        ).compute_id()
        return ctx


# ── XML ───────────────────────────────────────────────────────────────────────

_XML_HEADING_TAGS = {
    "title", "heading", "head", "header", "h1", "h2", "h3", "h4", "h5", "h6",
    "article-title", "source", "label", "name", "subtitle",
}
_XML_SKIP_TAGS = {
    "script", "style", "comment", "processing-instruction",
    "xref", "ref", "citation", "bibr", "ext-link",
}
_XML_MAX_BLOCKS = 250
_XML_MAX_LEAF_CHARS = 2_000
_XML_MAX_RAW_CHARS = 8_000
_XML_MAX_DEPTH = 50   # prevents RecursionError on pathologically nested XML


def _local(tag: str) -> str:
    return tag.split("}")[-1].lower() if "}" in tag else tag.lower()


def _collect_text(el: ET.Element) -> str:
    """Recursively collect all text from an element and its descendants."""
    parts = []
    if el.text:
        parts.append(el.text)
    for child in el:
        parts.append(_collect_text(child))
        if child.tail:
            parts.append(child.tail)
    return " ".join(p.strip() for p in parts if p.strip())


def _xml_to_blocks(root: ET.Element) -> tuple[list[Block], str | None, dict[str, int]]:
    limits: dict[str, int] = {}
    blocks: list[Block] = []
    idx = 0
    title: str | None = None

    def _walk(el: ET.Element, depth: int) -> None:
        nonlocal idx, title
        if idx >= _XML_MAX_BLOCKS:
            limits["block_limit"] = _XML_MAX_BLOCKS
        if depth > _XML_MAX_DEPTH:
            limits["depth_limit"] = _XML_MAX_DEPTH
        if idx >= _XML_MAX_BLOCKS or depth > _XML_MAX_DEPTH:
            return

        local = _local(el.tag)
        if local in _XML_SKIP_TAGS:
            return

        # Heading elements → emit as heading, don't recurse further
        if local in _XML_HEADING_TAGS:
            text = _collect_text(el).strip()
            if text and len(text) < 300:
                level = max(1, min(6, depth + 1))
                if not title and level <= 2:
                    title = text
                blocks.append(Block(type=BlockType.HEADING, content=text, level=level, index=idx))
                idx += 1
                return

        # Leaf element with meaningful text → paragraph
        child_count = len(list(el))
        direct_text = (el.text or "").strip()

        if child_count == 0 and len(direct_text) > 0:
            tag_name = _local(el.tag)
            # Prefix with tag name so short values (port numbers, dates, booleans) survive
            # the page-number cleaner and remain interpretable by downstream LLMs
            content = f"{tag_name}: {direct_text}" if tag_name not in _XML_HEADING_TAGS else direct_text
            if len(content) > _XML_MAX_LEAF_CHARS:
                limits["leaf_character_limit"] = _XML_MAX_LEAF_CHARS
            blocks.append(Block(type=BlockType.PARAGRAPH, content=content[:_XML_MAX_LEAF_CHARS], index=idx))
            idx += 1
            return

        # Leaf element with no text but data attributes (e.g. <metric value="25" unit="pct"/>)
        if child_count == 0 and not direct_text and el.attrib:
            _SKIP_ATTRS = {"id", "lang", "class", "type", "xmlns", "version", "encoding"}
            data_attrs = {k.split("}")[-1]: v for k, v in el.attrib.items()
                          if k.split("}")[-1].lower() not in _SKIP_ATTRS}
            if data_attrs:
                attr_text = " ".join(f"{k}: {v}" for k, v in data_attrs.items())
                if len(attr_text) > 5:
                    blocks.append(Block(type=BlockType.PARAGRAPH, content=attr_text, index=idx))
                    idx += 1
                    return

        # Container element with mostly-text leaf children → collect as paragraph
        # Skip if any child is itself a container (structural element, not text wrapper)
        if child_count > 0 and child_count <= 5 and not any(len(list(c)) > 0 for c in el):
            full_text = _collect_text(el).strip()
            if len(full_text) > 20 and len(full_text) < 1000 and full_text.count(" ") > 3:
                blocks.append(Block(type=BlockType.PARAGRAPH, content=full_text, index=idx))
                idx += 1
                return

        # Container element → emit name as heading if it carries identity, then recurse
        # Emit a heading when: element has attributes (e.g. <section id="4">) OR all its
        # children are leaves (e.g. <database><host/><port/></database>), so the parent
        # name survives as context for reverse-lookup questions.
        _SKIP_CONTAINER_ATTRS = {"xmlns", "version", "encoding", "lang", "class"}
        key_attrs = {k.split("}")[-1]: v for k, v in el.attrib.items()
                     if k.split("}")[-1].lower() not in _SKIP_CONTAINER_ATTRS}
        has_only_leaf_children = child_count > 0 and not any(len(list(c)) > 0 for c in el)
        if has_only_leaf_children or key_attrs:
            heading_text = _local(el.tag)
            if key_attrs:
                heading_text += " " + " ".join(f"{k}: {v}" for k, v in key_attrs.items())
            level = max(1, min(6, depth + 1))
            # Don't set document title from container names — only from _XML_HEADING_TAGS
            blocks.append(Block(type=BlockType.HEADING, content=heading_text, level=level, index=idx))
            idx += 1
        for child in el:
            _walk(child, depth + 1)

    _walk(root, 0)
    return blocks, title, limits


class XmlParser(ParserPlugin):
    name = "xml_parser"
    supported_types = ["xml"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        import chardet

        path = Path(ctx.source)
        raw = path.read_bytes()
        enc = chardet.detect(raw).get("encoding") or "utf-8"
        text = raw.decode(enc, errors="replace")

        blocks: list[Block] = [
            Block(type=BlockType.METADATA,
                  content=f"File: {path.name} | Size: {len(raw):,} bytes",
                  index=0),
        ]
        idx = 1

        try:
            root = ET.fromstring(text)  # nosec B314 — defusedxml preferred; stdlib is fallback only
        except ET.ParseError as e:
            ctx.error("XML_PARSE_ERROR", str(e))
            return ctx

        content_blocks, title, limits = _xml_to_blocks(root)
        for b in content_blocks:
            blocks.append(b.model_copy(update={"index": idx}))
            idx += 1

        # If very few blocks extracted, fall back to raw snippet
        if len(content_blocks) < 2:
            if len(text) > _XML_MAX_RAW_CHARS:
                limits["raw_character_limit"] = _XML_MAX_RAW_CHARS
            blocks.append(Block(
                type=BlockType.CODE_BLOCK,
                content=text[:_XML_MAX_RAW_CHARS],
                language="xml",
                index=idx,
            ))

        if limits:
            labels = {
                "block_limit": "content blocks",
                "depth_limit": "traversal depth",
                "leaf_character_limit": "leaf characters",
                "raw_character_limit": "raw preview characters",
            }
            details = ", ".join(f"{labels[key]} ({value})" for key, value in limits.items())
            ctx.warn(
                code="W_XML_EXTRACTION_LIMIT",
                message=f"XML extraction limited by {details}. Check the source for omitted content.",
                source=str(path),
                metadata={"parser": self.name, "warning_maturity": "candidate", **limits},
            )

        ctx.document = Document(
            source=str(path), file_type="xml",
            title=title or path.stem,
            pages=1, blocks=blocks,
        ).compute_id()
        return ctx


# ── RSS / ATOM ────────────────────────────────────────────────────────────────

class FeedParser(ParserPlugin):
    name = "feed_parser"
    supported_types = ["rss", "atom"]

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        import feedparser

        path = Path(ctx.source)
        raw = path.read_bytes()

        feed = feedparser.parse(raw)
        ext = path.suffix.lstrip(".").lower()

        feed_title = feed.feed.get("title", path.stem)
        feed_desc  = feed.feed.get("description") or feed.feed.get("subtitle", "")
        feed_link  = feed.feed.get("link", "")

        blocks: list[Block] = [
            Block(type=BlockType.HEADING, content=feed_title, level=1, index=0),
        ]
        if feed_desc:
            blocks.append(Block(type=BlockType.PARAGRAPH, content=feed_desc, index=1))
        if feed_link:
            blocks.append(Block(type=BlockType.METADATA, content=f"Source: {feed_link}", index=len(blocks)))

        idx = len(blocks)
        if len(feed.entries) > _MAX_FEED_ITEMS:
            total = len(feed.entries)
            ctx.warn(
                code="W_FEED_ENTRY_LIMIT",
                message=f"Feed preview limited to the first {_MAX_FEED_ITEMS} of {total} parsed entries.",
                source=str(path),
                metadata={
                    "parser": self.name,
                    "entry_limit": _MAX_FEED_ITEMS,
                    "available_entry_count": total,
                    "omitted_entry_count": total - _MAX_FEED_ITEMS,
                    "warning_maturity": "candidate",
                },
            )
        clipped_summaries = 0
        omitted_characters = 0
        for entry in feed.entries[:_MAX_FEED_ITEMS]:
            entry_title   = entry.get("title", "").strip()
            entry_summary = (entry.get("summary") or entry.get("content", [{}])[0].get("value", "")).strip()
            entry_link    = entry.get("link", "")
            entry_date    = entry.get("published") or entry.get("updated", "")

            if entry_title:
                blocks.append(Block(type=BlockType.HEADING, content=entry_title, level=2, index=idx))
                idx += 1
            if entry_date or entry_link:
                meta = " | ".join(filter(None, [entry_date, entry_link]))
                blocks.append(Block(type=BlockType.METADATA, content=meta, index=idx))
                idx += 1
            if entry_summary:
                from bs4 import BeautifulSoup
                clean = BeautifulSoup(entry_summary, "html.parser").get_text(separator=" ", strip=True)
                if clean:
                    if len(clean) > _MAX_FEED_SUMMARY_CHARS:
                        clipped_summaries += 1
                        omitted_characters += len(clean) - _MAX_FEED_SUMMARY_CHARS
                    blocks.append(Block(
                        type=BlockType.PARAGRAPH, content=clean[:_MAX_FEED_SUMMARY_CHARS], index=idx,
                    ))
                    idx += 1

        if clipped_summaries:
            ctx.warn(
                code="W_FEED_SUMMARY_LIMIT",
                message=(
                    f"Feed preview clipped {clipped_summaries} cleaned summaries at "
                    f"{_MAX_FEED_SUMMARY_CHARS} characters each, omitting {omitted_characters} characters."
                ),
                source=str(path),
                metadata={
                    "parser": self.name,
                    "character_limit": _MAX_FEED_SUMMARY_CHARS,
                    "clipped_summary_count": clipped_summaries,
                    "omitted_character_count": omitted_characters,
                    "warning_maturity": "candidate",
                },
            )

        ctx.document = Document(
            source=str(path), file_type=ext,
            title=feed_title,
            pages=1, blocks=blocks,
            metadata={"entries": len(feed.entries)},
        ).compute_id()
        return ctx


register_parser("json",  JsonParser)
register_parser("jsonl", JsonlParser)
register_parser("ndjson", JsonlParser)
register_parser("xml",   XmlParser)
register_parser("rss",   FeedParser)
register_parser("atom",  FeedParser)
