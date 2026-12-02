"""In-memory lexical retrieval: BM25 + exact identifier coverage."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from models import ScoredChunk, SourceChunk

TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9_./-]+")
STOPWORDS = {
    "что", "как", "какие", "какой", "какая", "где", "почему", "при", "в", "на",
    "по", "и", "с", "для", "это", "the", "what", "is", "are", "a", "an", "of",
    "true", "false", "none", "null", "b",
}


@dataclass(frozen=True)
class LexicalDocument:
    chunk: SourceChunk
    tokens: tuple[str, ...]
    token_counts: dict[str, int]


def tokenize(text: str) -> list[str]:
    return [item.casefold() for item in TOKEN_RE.findall(text)]


def _identifier_candidates(raw_tokens: list[str]) -> list[str]:
    result: list[str] = []
    for raw in raw_tokens:
        token = raw.strip("./")
        if not token:
            continue
        lowered = token.casefold()
        if lowered in STOPWORDS or len(token) < 2:
            continue
        is_identifier = (
            "_" in token
            or "." in token
            or "/" in token
            or "--" in raw
            or any(char.isdigit() for char in token)
            or (
                token.isascii()
                and any(char.isupper() for char in token)
                and any(char.islower() for char in token)
            )
        )
        if not is_identifier:
            continue
        values = [token]
        if "." in token:
            parts = [part for part in token.split(".") if part]
            if len(parts) > 1 and not all(part.isdigit() for part in parts):
                values.extend(parts)
        result.extend(values)
    # Deduplicate case-insensitively, preserve the first spelling.
    seen: set[str] = set()
    ordered: list[str] = []
    for item in result:
        folded = item.casefold()
        if folded not in seen:
            seen.add(folded)
            ordered.append(item)
    return ordered


def extract_identifiers(query: str) -> list[str]:
    return _identifier_candidates(TOKEN_RE.findall(query))


class LexicalIndex:
    def __init__(self, chunks: list[SourceChunk], *, k1: float = 1.2, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.chunks = chunks
        self.documents: list[LexicalDocument] = []
        for chunk in chunks:
            tokens = tokenize(chunk.text)
            self.documents.append(
                LexicalDocument(chunk=chunk, tokens=tuple(tokens), token_counts=dict(Counter(tokens)))
            )
        self.N = len(self.documents)
        self.avgdl = (
            sum(len(document.tokens) for document in self.documents) / self.N
            if self.N
            else 0.0
        )
        self.df: Counter = Counter()
        for document in self.documents:
            self.df.update(set(document.tokens))
        self.idf = {
            term: math.log(1 + (self.N - freq + 0.5) / (freq + 0.5))
            for term, freq in self.df.items()
        }

    def _bm25(self, query_tokens: list[str], document: LexicalDocument) -> float:
        score = 0.0
        length = len(document.tokens)
        for term in query_tokens:
            tf = document.token_counts.get(term, 0)
            if not tf:
                continue
            denominator = tf + self.k1 * (1 - self.b + self.b * length / self.avgdl)
            score += self.idf.get(term, 0.0) * tf * (self.k1 + 1) / denominator
        return score

    def search(self, query: str, raw_k: int = 20) -> list[ScoredChunk]:
        query_tokens = tokenize(query)
        identifiers = [item.casefold() for item in extract_identifiers(query)]
        scored: list[ScoredChunk] = []
        for document in self.documents:
            token_set = set(document.tokens)
            matched = [identifier for identifier in identifiers if identifier in token_set]
            coverage = len(matched) / len(identifiers) if identifiers else 0.0
            scored.append(
                ScoredChunk(
                    chunk=document.chunk,
                    lexical_score=self._bm25(query_tokens, document),
                    exact_coverage=coverage,
                    exact_hits=len(matched),
                    origin="lexical",
                )
            )
        # Coverage-first tier: exact identifiers dominate BM25. No tuned numeric boost.
        exact_tier = [item for item in scored if item.exact_coverage > 0]
        regular_tier = [item for item in scored if item.exact_coverage <= 0]
        exact_tier.sort(key=lambda item: (
            -item.exact_coverage,
            -item.exact_hits,
            -(item.lexical_score or 0.0),
            item.chunk.chunk_id,
        ))
        regular_tier.sort(key=lambda item: (
            -(item.lexical_score or 0.0),
            item.chunk.chunk_id,
        ))
        ordered = exact_tier + regular_tier
        result: list[ScoredChunk] = []
        seen: set[tuple[str, int, int]] = set()
        for item in ordered:
            key = (item.chunk.source, item.chunk.char_start, item.chunk.char_end)
            if key in seen:
                continue
            seen.add(key)
            item.lexical_rank = len(result) + 1
            result.append(item)
            if len(result) >= raw_k:
                break
        return result
