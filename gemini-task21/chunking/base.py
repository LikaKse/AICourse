"""Общие утилиты chunking."""

from __future__ import annotations

from dataclasses import replace

from models import Chunk, Document, stable_hash
from normalize import LineIndex


def make_chunk(
    document: Document,
    *,
    strategy: str,
    ordinal: int,
    text: str,
    char_start: int,
    char_end: int,
    section_path: tuple[str, ...],
    section: str,
    chunk_type: str,
    context_header: str = "",
    overlap_prev: int = 0,
    is_continuation: bool = False,
    forced_split: bool = False,
    split_reason: str = "",
    parent_block_id: str = "",
    parent_chunk_id: str = "",
    token_limit_adjusted: bool = False,
    metadata: dict | None = None,
) -> Chunk:
    line_index = LineIndex.from_text(document.text)
    line_start, line_end = line_index.line_span(char_start, char_end)
    chunk_id = "chk_" + stable_hash(
        [document.document_id, strategy, ordinal, char_start, char_end, text]
    )[:20]
    return Chunk(
        chunk_id=chunk_id,
        document_id=document.document_id,
        strategy=strategy,
        ordinal=ordinal,
        text=text,
        context_header=context_header,
        section=section or document.title,
        section_path=section_path,
        chunk_type=chunk_type,
        char_start=char_start,
        char_end=char_end,
        line_start=line_start,
        line_end=line_end,
        overlap_prev=max(0, overlap_prev),
        is_continuation=is_continuation,
        forced_split=forced_split,
        split_reason=split_reason,
        parent_block_id=parent_block_id,
        parent_chunk_id=parent_chunk_id,
        token_limit_adjusted=token_limit_adjusted,
        metadata=metadata or {},
    )


def clone_with_span(
    chunk: Chunk,
    document: Document,
    *,
    text: str,
    char_start: int,
    char_end: int,
    ordinal: int,
    is_continuation: bool,
    split_reason: str,
) -> Chunk:
    return replace(
        make_chunk(
            document,
            strategy=chunk.strategy,
            ordinal=ordinal,
            text=text,
            char_start=char_start,
            char_end=char_end,
            section_path=chunk.section_path,
            section=chunk.section,
            chunk_type=chunk.chunk_type,
            context_header=chunk.context_header,
            overlap_prev=0,
            is_continuation=is_continuation,
            forced_split=True,
            split_reason=split_reason,
            parent_block_id=chunk.parent_block_id,
            parent_chunk_id=chunk.parent_chunk_id or chunk.chunk_id,
            token_limit_adjusted=True,
            metadata=dict(chunk.metadata),
        ),
        metadata={**chunk.metadata, "token_limit_adjusted": True},
    )
