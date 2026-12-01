"""Полный пайплайн индексации."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import config
from chunking import FixedChunker, StructuralChunker
from corpus import corpus_hash, load_documents, load_manifest
from embeddings import Embedder, validate_vectors
from models import Chunk, Document, IndexConfig
from storage import IndexStore
from token_budget import TokenBudget


@dataclass
class BuildResult:
    family: str
    index_id: str
    chunks: int
    documents: int
    skipped: bool
    build_fingerprint: str


def config_for(family: str) -> IndexConfig:
    if family == "fixed":
        return IndexConfig(
            index_family="fixed",
            chunk_size=config.FIXED_CHUNK_SIZE,
            chunk_overlap=config.FIXED_OVERLAP,
            structural_min_chars=config.STRUCTURAL_MIN_CHARS,
            structural_max_chars=config.STRUCTURAL_MAX_CHARS,
            structural_overlap=config.STRUCTURAL_OVERLAP,
            token_budget=config.TOKEN_BUDGET,
            model_name=config.MODEL_NAME,
            model_revision=config.MODEL_REVISION,
            tokenizer_name=config.TOKENIZER_NAME,
            tokenizer_revision=config.TOKENIZER_REVISION,
            embedding_dim=config.EMBEDDING_DIM,
            algorithm_version=config.ALGORITHM_VERSION,
            schema_version=config.SCHEMA_VERSION,
        )
    if family == "structural":
        return IndexConfig(
            index_family="structural",
            chunk_size=config.STRUCTURAL_MAX_CHARS,
            chunk_overlap=config.STRUCTURAL_OVERLAP,
            structural_min_chars=config.STRUCTURAL_MIN_CHARS,
            structural_max_chars=config.STRUCTURAL_MAX_CHARS,
            structural_overlap=config.STRUCTURAL_OVERLAP,
            token_budget=config.TOKEN_BUDGET,
            model_name=config.MODEL_NAME,
            model_revision=config.MODEL_REVISION,
            tokenizer_name=config.TOKENIZER_NAME,
            tokenizer_revision=config.TOKENIZER_REVISION,
            embedding_dim=config.EMBEDDING_DIM,
            algorithm_version=config.ALGORITHM_VERSION,
            schema_version=config.SCHEMA_VERSION,
        )
    raise ValueError(f"Неизвестная семья индекса: {family}")


def chunk_documents(family: str, documents: list[Document]) -> list[Chunk]:
    if family == "fixed":
        chunker = FixedChunker(config.FIXED_CHUNK_SIZE, config.FIXED_OVERLAP)
    elif family == "structural":
        chunker = StructuralChunker(
            config.STRUCTURAL_MAX_CHARS,
            config.STRUCTURAL_MIN_CHARS,
            config.STRUCTURAL_OVERLAP,
        )
    else:
        raise ValueError(f"Неизвестная семья индекса: {family}")
    chunks: list[Chunk] = []
    for document in documents:
        chunks.extend(chunker.chunk(document))
    return chunks


def build_index(
    family: str,
    store: IndexStore,
    embedder: Embedder,
    *,
    rebuild: bool = False,
    limit: int | None = None,
) -> BuildResult:
    manifest = load_manifest()
    documents = load_documents(manifest, limit=limit)
    corpus_digest = corpus_hash(manifest)
    cfg = config_for(family)
    fingerprint = cfg.build_fingerprint(corpus_digest)
    try:
        active = store.resolve_active(family)
        active_row = store.get_index(active)
        if active_row["build_fingerprint"] == fingerprint and not rebuild:
            return BuildResult(
                family=family,
                index_id=active,
                chunks=int(active_row["chunk_count"]),
                documents=int(active_row["document_count"]),
                skipped=True,
                build_fingerprint=fingerprint,
            )
    except Exception:
        pass

    chunks = chunk_documents(family, documents)
    if not chunks:
        raise RuntimeError(f"Для {family} не получилось ни одного чанка")
    budget = TokenBudget(
        embedder,
        budget=config.TOKEN_BUDGET,
        hard_limit=config.MODEL_MAX_TOKENS,
        max_chars=cfg.chunk_size,
    )
    chunks = budget.apply(chunks, {doc.document_id: doc for doc in documents})
    texts = [budget.embedding_text(chunk) for chunk in chunks]
    vectors = embedder.embed_texts(texts)
    validate_vectors(vectors, expected_dim=config.EMBEDDING_DIM)
    for chunk, vector in zip(chunks, vectors):
        chunk.embedding = np.asarray(vector, dtype="<f4").tobytes()
        chunk.embedding_dim = int(vector.shape[0])
        chunk.embedding_norm = float(np.linalg.norm(vector))
    index_id = store.write_build(
        config=cfg,
        corpus_hash=corpus_digest,
        build_fingerprint=fingerprint,
        documents=documents,
        chunks=chunks,
        vectors=vectors,
    )
    return BuildResult(
        family=family,
        index_id=index_id,
        chunks=len(chunks),
        documents=len(documents),
        skipped=False,
        build_fingerprint=fingerprint,
    )


def build_all(store: IndexStore, embedder: Embedder, *, rebuild: bool = False) -> list[BuildResult]:
    return [
        build_index(family, store, embedder, rebuild=rebuild)
        for family in ("fixed", "structural")
    ]
