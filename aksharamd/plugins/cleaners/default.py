from __future__ import annotations

import re
import unicodedata

from ...context import CompilationContext
from ...models.block import BlockType
from ...utils import strip_layout_marks
from ..base import CleanerPlugin
from ..registry import register_plugin


def _normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = strip_layout_marks(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class DefaultCleaner(CleanerPlugin):
    name = "default_cleaner"
    priority = 10

    def execute(self, ctx: CompilationContext) -> CompilationContext:
        if ctx.document is None:
            return ctx

        blocks = ctx.document.blocks
        cleaned = []

        for block in blocks:
            # Numeric text (including apparent page labels) can be source facts.
            # Without furniture provenance, preserve it.
            # Normalize text content — skip LIST/CODE blocks whose indentation is meaningful
            if block.type not in (BlockType.LIST, BlockType.CODE_BLOCK, BlockType.BLOCKQUOTE, BlockType.ADMONITION):
                block = block.model_copy(update={"content": _normalize_text(block.content)})
            # Keep block if it has content OR is an IMAGE (images may have empty alt text)
            if block.content or block.type == BlockType.IMAGE:
                cleaned.append(block)

        ctx.document = ctx.document.model_copy(update={"blocks": cleaned})
        return ctx


register_plugin(DefaultCleaner)
