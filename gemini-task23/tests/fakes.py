"""Fixtures for Day23 tests."""

from __future__ import annotations

from models import SourceChunk


def chunk(chunk_id: str, text: str, *, source="doc.md", section="Section", start=0, end=None) -> SourceChunk:
    return SourceChunk(
        chunk_id=chunk_id,
        document_id="doc",
        source=source,
        title="Title",
        section=section,
        section_path=(section,),
        text=text,
        char_start=start,
        char_end=end if end is not None else start + len(text),
        line_start=1,
        line_end=1,
        token_count=len(text.split()),
    )
