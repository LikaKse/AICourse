"""Reciprocal Rank Fusion for vector and lexical candidates."""

from __future__ import annotations

from dataclasses import dataclass

from models import ScoredChunk


@dataclass
class FusedItem:
    chunk: ScoredChunk
    vector_rank: int | None
    lexical_rank: int | None
    vector_contribution: float
    lexical_contribution: float
    rrf_score: float
    origin: str
    chunk_ids: list[str]
    exact_coverage: float
    exact_hits: int
    final_rank: int | None = None


def reciprocal_rank_fusion(
    vector: list[ScoredChunk],
    lexical: list[ScoredChunk],
    *,
    k: int = 60,
    vector_weight: float = 1.0,
    lexical_weight: float = 1.0,
    top_k: int = 5,
) -> list[FusedItem]:
    by_key: dict[tuple[str, int, int], dict] = {}
    for item in vector:
        key = (item.chunk.source, item.chunk.char_start, item.chunk.char_end)
        entry = by_key.setdefault(
            key,
            {
                "vector": None,
                "lexical": None,
                "chunk_ids": [],
                "exact_coverage": 0.0,
                "exact_hits": 0,
            },
        )
        if entry["vector"] is None or (item.vector_rank or 10**9) < (entry["vector"].vector_rank or 10**9):
            entry["vector"] = item
        if item.chunk.chunk_id not in entry["chunk_ids"]:
            entry["chunk_ids"].append(item.chunk.chunk_id)
    for item in lexical:
        key = (item.chunk.source, item.chunk.char_start, item.chunk.char_end)
        entry = by_key.setdefault(
            key,
            {
                "vector": None,
                "lexical": None,
                "chunk_ids": [],
                "exact_coverage": 0.0,
                "exact_hits": 0,
            },
        )
        if entry["lexical"] is None or (item.lexical_rank or 10**9) < (entry["lexical"].lexical_rank or 10**9):
            entry["lexical"] = item
        entry["exact_coverage"] = max(entry["exact_coverage"], item.exact_coverage)
        entry["exact_hits"] = max(entry["exact_hits"], item.exact_hits)
        if item.chunk.chunk_id not in entry["chunk_ids"]:
            entry["chunk_ids"].append(item.chunk.chunk_id)

    items: list[FusedItem] = []
    for key, entry in by_key.items():
        vector_item: ScoredChunk | None = entry["vector"]
        lexical_item: ScoredChunk | None = entry["lexical"]
        vector_rank = vector_item.vector_rank if vector_item else None
        lexical_rank = lexical_item.lexical_rank if lexical_item else None
        v_contrib = vector_weight / (k + vector_rank) if vector_rank else 0.0
        l_contrib = lexical_weight / (k + lexical_rank) if lexical_rank else 0.0
        if vector_item and lexical_item:
            origin = "both"
        elif vector_item:
            origin = "vector"
        else:
            origin = "lexical"
        representative = vector_item or lexical_item
        if representative is None:
            continue
        representative = ScoredChunk(
            chunk=representative.chunk,
            vector_score=vector_item.vector_score if vector_item else None,
            vector_rank=vector_rank,
            lexical_score=lexical_item.lexical_score if lexical_item else None,
            lexical_rank=lexical_rank,
            exact_coverage=entry["exact_coverage"],
            exact_hits=entry["exact_hits"],
            rrf_score=round(v_contrib + l_contrib, 9),
            origin=origin,
        )
        items.append(
            FusedItem(
                chunk=representative,
                vector_rank=vector_rank,
                lexical_rank=lexical_rank,
                vector_contribution=round(v_contrib, 9),
                lexical_contribution=round(l_contrib, 9),
                rrf_score=round(v_contrib + l_contrib, 9),
                origin=origin,
                chunk_ids=list(entry["chunk_ids"]),
                exact_coverage=entry["exact_coverage"],
                exact_hits=entry["exact_hits"],
            )
        )
    items.sort(
        key=lambda item: (
            -item.rrf_score,
            -item.vector_contribution,
            -item.lexical_contribution,
            item.vector_rank if item.vector_rank is not None else 10**9,
            item.lexical_rank if item.lexical_rank is not None else 10**9,
            item.chunk.chunk.chunk_id,
            item.chunk.chunk.source,
            item.chunk.chunk.char_start,
            item.chunk.chunk.char_end,
        )
    )
    for index, item in enumerate(items, start=1):
        item.final_rank = index
        item.chunk.final_rank = index
    return items
