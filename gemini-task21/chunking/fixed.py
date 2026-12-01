"""Стратегия A: fixed-size chunking."""

from __future__ import annotations

from models import Chunk, Document
from chunking.base import make_chunk


class FixedChunker:
    strategy = "fixed"

    def __init__(self, chunk_size: int = 1000, overlap: int = 200) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size должен быть > 0")
        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap должен быть >= 0 и < chunk_size")
        self.chunk_size = chunk_size
        self.overlap = overlap

    def chunk(self, document: Document) -> list[Chunk]:
        text = document.text
        if not text.strip():
            return []
        chunks: list[Chunk] = []
        step = self.chunk_size - self.overlap
        start = 0
        ordinal = 0
        previous_end = 0
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            body = text[start:end]
            if body.strip():
                ordinal += 1
                path, heading = document.structure.nearest_heading(start) if document.structure else ((), "")
                section = heading or document.title
                chunks.append(
                    make_chunk(
                        document,
                        strategy=self.strategy,
                        ordinal=ordinal,
                        text=body,
                        char_start=start,
                        char_end=end,
                        section_path=path,
                        section=section,
                        chunk_type="fixed",
                        context_header="",
                        overlap_prev=max(0, previous_end - start),
                        is_continuation=ordinal > 1,
                    )
                )
            previous_end = end
            if end >= len(text):
                break
            next_start = end - self.overlap
            if next_start <= start:
                raise RuntimeError("fixed chunking не продвигается")
            start = next_start
        return chunks
