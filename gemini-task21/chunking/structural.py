"""Стратегия B: structural chunking."""

from __future__ import annotations

import re

from chunking.base import make_chunk
from models import Block, Chunk, Document
from normalize import sentence_spans


class StructuralChunker:
    strategy = "structural"

    def __init__(self, max_chars: int = 1000, min_chars: int = 250, overlap: int = 0) -> None:
        if max_chars <= 0 or min_chars < 0 or min_chars > max_chars:
            raise ValueError("Некорректные structural min/max")
        if overlap < 0 or overlap >= max_chars:
            raise ValueError("Некорректный structural overlap")
        self.max_chars = max_chars
        self.min_chars = min_chars
        self.overlap = overlap

    def _header(self, document: Document, path: tuple[str, ...], block: Block) -> str:
        lines = [f"Файл: {document.source}", f"Секция: {' > '.join(path) if path else document.title}"]
        signature = block.metadata.get("signature")
        if signature:
            lines.append("Сигнатура: " + signature.strip().splitlines()[0])
        header = "\n".join(lines)
        return header[:400]

    def _table_parts(self, document: Document, block: Block) -> list[tuple[int, int, str]]:
        rows = block.metadata.get("rows") or []
        header_end = block.metadata.get("header_end", block.char_start)
        if not rows:
            return self._split_lines(document.text, block.char_start, block.char_end)
        parts: list[tuple[int, int, str]] = []
        current_start = block.char_start
        current_end = header_end
        for row_start, row_end in rows:
            if current_end > current_start and (row_end - block.char_start) > self.max_chars:
                parts.append((current_start, current_end, "table_too_large"))
                current_start = block.char_start
                current_end = header_end
            current_end = row_end
        if current_end > current_start:
            parts.append((current_start, current_end, "table_too_large"))
        return parts

    def _list_parts(self, document: Document, block: Block) -> list[tuple[int, int, str]]:
        items = block.metadata.get("items") or []
        intro_end = block.metadata.get("intro_end", block.char_start)
        if not items:
            return self._split_lines(document.text, block.char_start, block.char_end)
        parts: list[tuple[int, int, str]] = []
        current_start = block.char_start
        current_end = intro_end
        for item_start, item_end in items:
            if (item_end - block.char_start) > self.max_chars and current_end > current_start:
                parts.append((current_start, current_end, "list_too_large"))
                current_start = block.char_start
                current_end = intro_end
            current_end = item_end
        if current_end > current_start:
            parts.append((current_start, current_end, "list_too_large"))
        return parts

    def _split_lines(self, text: str, start: int, end: int) -> list[tuple[int, int, str]]:
        """Делит по строкам, предпочитая пустые строки."""
        segment = text[start:end]
        if len(segment) <= self.max_chars:
            return [(start, end, "")]
        lines = segment.splitlines(keepends=True)
        offsets = []
        cursor = start
        for line in lines:
            offsets.append((cursor, cursor + len(line)))
            cursor += len(line)
        parts: list[tuple[int, int, str]] = []
        p_start = start
        p_end = start
        for a, b in offsets:
            if b - p_start > self.max_chars and p_end > p_start:
                parts.append((p_start, p_end, "code_too_large"))
                p_start = a
            p_end = b
        if p_end > p_start:
            parts.append((p_start, p_end, "code_too_large"))
        return parts

    def _paragraph_parts(self, document: Document, block: Block) -> list[tuple[int, int, str]]:
        text = document.text
        spans = sentence_spans(text, block.char_start, block.char_end)
        if not spans:
            return self._split_lines(text, block.char_start, block.char_end)
        parts: list[tuple[int, int, str]] = []
        p_start, p_end = spans[0]
        for a, b in spans[1:]:
            if b - p_start > self.max_chars and p_end > p_start:
                parts.append((p_start, p_end, "paragraph_too_large"))
                p_start, p_end = a, b
            else:
                p_end = b
        parts.append((p_start, p_end, "paragraph_too_large"))
        return parts

    def _parts(self, document: Document, block: Block) -> list[tuple[int, int, str]]:
        if len(block.text) <= self.max_chars:
            return [(block.char_start, block.char_end, "")]
        if block.kind == "table":
            return self._table_parts(document, block)
        if block.kind == "list":
            return self._list_parts(document, block)
        if block.kind in {"code", "function", "class", "imports", "module", "docstring"}:
            return self._split_lines(document.text, block.char_start, block.char_end)
        return self._paragraph_parts(document, block)

    def chunk(self, document: Document) -> list[Chunk]:
        if not document.structure or not document.structure.blocks:
            return []
        chunks: list[Chunk] = []
        ordinal = 0
        current_start: int | None = None
        current_end: int | None = None
        current_path: tuple[str, ...] = ()
        current_kinds: set[str] = set()
        current_block_ids: list[str] = []
        current_reason = ""
        section_chunk_index = 0

        def flush() -> None:
            nonlocal ordinal, current_start, current_end, current_kinds, current_block_ids, section_chunk_index, current_reason
            if current_start is None or current_end is None:
                return
            body = document.text[current_start:current_end]
            if not body.strip():
                current_start = current_end = None
                return
            ordinal += 1
            section = current_path[-1] if current_path else document.title
            chunk_type = next(iter(current_kinds)) if len(current_kinds) == 1 else "mixed"
            block_id = current_block_ids[0] if current_block_ids else ""
            block = next((b for b in document.structure.blocks if b.block_id == block_id), None)
            header = self._header(document, current_path, block) if block else (
                f"Файл: {document.source}\nСекция: {section}"
            )
            chunks.append(
                make_chunk(
                    document,
                    strategy=self.strategy,
                    ordinal=ordinal,
                    text=body,
                    char_start=current_start,
                    char_end=current_end,
                    section_path=current_path,
                    section=section,
                    chunk_type=chunk_type,
                    context_header=header,
                    overlap_prev=0,
                    is_continuation=section_chunk_index > 0,
                    parent_block_id=block_id,
                    forced_split=bool(current_reason),
                    split_reason=current_reason,
                    metadata={"block_ids": list(current_block_ids)},
                )
            )
            section_chunk_index += 1
            current_start = current_end = None
            current_kinds = set()
            current_block_ids = []
            current_reason = ""

        for block in document.structure.blocks:
            path = block.section_path
            if current_path and path != current_path:
                flush()
                section_chunk_index = 0
            current_path = path
            parts = self._parts(document, block)
            for part_start, part_end, reason in parts:
                part_len = part_end - part_start
                heading_only = current_kinds == {"heading"}
                if (
                    current_start is not None
                    and (part_end - current_start) > self.max_chars
                    and not heading_only
                ):
                    flush()
                    section_chunk_index = 0
                if current_start is None:
                    current_start = part_start
                current_end = part_end
                current_kinds.add(block.kind)
                if block.block_id not in current_block_ids:
                    current_block_ids.append(block.block_id)
                if reason:
                    # Немедленно фиксируем крупный блок, чтобы не смешивать его с соседями.
                    current_reason = reason
                    flush()
                    section_chunk_index = 0
                if part_len < self.min_chars and current_start is not None:
                    # Маленькие части всё равно сохраняем: минимальный размер не должен
                    # склеивать разные секции.
                    pass
        flush()

        return chunks
