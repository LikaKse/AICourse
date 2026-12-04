"""Small deterministic fixtures for Day24 tests."""

from __future__ import annotations

import settings
from models import GateThresholds, RetrievedEvidence, SourceChunk


def chunk(
    text: str,
    *,
    chunk_id: str = "chk_test",
    source: str = "doc.md",
    section: str = "Section",
    start: int = 0,
    title: str = "Title",
) -> SourceChunk:
    return SourceChunk(
        chunk_id=chunk_id,
        document_id="doc_test",
        source=source,
        title=title,
        section=section,
        section_path=(section,),
        text=text,
        char_start=start,
        char_end=start + len(text),
        line_start=1,
        line_end=max(1, text.count("\n") + 1),
        token_count=len(text.split()),
    )


def evidence(
    text: str,
    *,
    score: float = 0.9,
    rank: int = 1,
    chunk_id: str | None = None,
    source: str = "doc.md",
    section: str = "Section",
) -> RetrievedEvidence:
    return RetrievedEvidence(
        rank=rank,
        score=score,
        chunk=chunk(
            text,
            chunk_id=chunk_id or f"chk_{rank}",
            source=source,
            section=section,
        ),
    )


def thresholds(
    cosine: float = 0.8,
    anchor: float = 0.5,
    min_chunks: int = 1,
) -> GateThresholds:
    return GateThresholds(
        cosine_threshold=cosine,
        anchor_threshold=anchor,
        min_supporting_chunks=min_chunks,
        calibration_dataset_sha256="dataset",
        calibration_results_sha256="results",
        schema_version=settings.THRESHOLD_SCHEMA_VERSION,
        warning="test",
    )
