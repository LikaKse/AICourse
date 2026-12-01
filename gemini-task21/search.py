"""Поиск по активному индексу."""

from __future__ import annotations

import numpy as np

from embeddings import Embedder
from storage import IndexStore


def search(store: IndexStore, family: str, query: str, embedder: Embedder, top_k: int = 5) -> list[dict]:
    index_id = store.resolve_active(family)
    records = store.read_chunks_by_build(index_id)
    vectors = store.read_embeddings(index_id)
    if not records or vectors.size == 0:
        return []
    query_vector = embedder.embed_query(query)
    scores = vectors @ query_vector
    order = np.argsort(-scores)[:top_k]
    results = []
    for idx in order:
        record = records[int(idx)]
        results.append(
            {
                "score": round(float(scores[int(idx)]), 6),
                "family": family,
                "index_id": index_id,
                "chunk_id": record.chunk_id,
                "source": record.source,
                "title": record.title,
                "section": record.section,
                "line_start": record.line_start,
                "line_end": record.line_end,
                "text": record.text[:500],
            }
        )
    return results
