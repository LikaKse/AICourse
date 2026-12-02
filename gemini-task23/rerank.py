"""MMR diversity reranking. This is not a relevance filter."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from models import ScoredChunk


def mmr_rerank(
    candidates: list[ScoredChunk],
    query_vector: np.ndarray,
    *,
    top_k: int = 5,
    lambda_: float = 0.7,
) -> list[ScoredChunk]:
    if not candidates:
        return []
    selected: list[ScoredChunk] = []
    remaining = list(candidates)
    while remaining and len(selected) < top_k:
        best_item = None
        best_score = None
        for item in remaining:
            vector = getattr(item, "embedding", None)
            if vector is None:
                query_sim = item.vector_score or 0.0
            else:
                query_sim = float(np.dot(query_vector, vector))
            if selected:
                redundancy = max(
                    float(np.dot(vector, other.embedding))
                    if vector is not None and getattr(other, "embedding", None) is not None
                    else 0.0
                    for other in selected
                )
            else:
                redundancy = 0.0
            score = lambda_ * query_sim - (1 - lambda_) * redundancy
            candidate_key = (
                -score,
                -(item.vector_score or 0.0),
                item.vector_rank if item.vector_rank is not None else 10**9,
                item.chunk.chunk_id,
            )
            if best_score is None or candidate_key < best_score:
                best_score = candidate_key
                best_item = item
        if best_item is None:
            break
        selected_item = replace(best_item, mmr_score=round(-best_score[0], 6))
        selected.append(selected_item)
        remaining.remove(best_item)
    result: list[ScoredChunk] = []
    for rank, item in enumerate(selected, start=1):
        item.final_rank = rank
        item.decision = "selected"
        item.reason = "mmr_selected"
        result.append(item)
    return result
