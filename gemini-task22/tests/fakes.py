"""Offline fakes for Day22 tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from models import Question, RetrievalResult, RetrievedChunk
from retrieval import IndexRetriever
from task21_adapter import ActiveIndex


class FakeReader:
    db_path = Path("/tmp/fake-task21.db")

    def active(self, family):
        return ActiveIndex(
            index_id=f"fake-{family}",
            family=family,
            build_fingerprint=f"fingerprint-{family}",
            status="ready",
            chunk_count=1,
        )

    def sha256(self):
        return "fake-db-sha"

    def load_family(self, family):
        raise AssertionError("FakeReader.load_family should not be called with FakeRetriever")

    def close(self):
        pass


class FakeRetriever:
    def __init__(self, *, miss: bool = False) -> None:
        self.miss = miss
        self.calls: list[tuple[str, str]] = []

    def retrieve(self, question: Question, family: str, top_k: int = 5) -> RetrievalResult:
        self.calls.append((question.id, family))
        if self.miss:
            result = RetrievalResult(
                question_id=question.id,
                family=family,
                index_id=f"fake-{family}",
                chunks=[],
            )
            IndexRetriever.evaluate_evidence(question, result, top_k)
            return result
        groups = question.evidence_groups
        chunks = []
        for index, group in enumerate(groups, start=1):
            anchors = list(group.all_of) + list(group.any_of)
            text = f"{question.expected_section}\n" + " ".join(anchors)
            chunks.append(
                RetrievedChunk(
                    rank=index,
                    score=1.0 - index / 100,
                    chunk_id=f"{question.id}-chunk-{index}",
                    source=question.expected_source,
                    title="Fake title",
                    section=question.expected_section,
                    section_path=(question.expected_section,),
                    line_start=1,
                    line_end=1,
                    char_start=0,
                    char_end=len(text),
                    text=text,
                )
            )
        result = RetrievalResult(
            question_id=question.id,
            family=family,
            index_id=f"fake-{family}",
            chunks=chunks[:top_k],
        )
        IndexRetriever.evaluate_evidence(question, result, top_k)
        return result

    def index_info(self, families):
        return {family: {"index_id": f"fake-{family}"} for family in families}


class SpyRetriever(FakeRetriever):
    def __init__(self):
        super().__init__()
        self.called = False

    def retrieve(self, question, family, top_k=5):
        self.called = True
        return super().retrieve(question, family, top_k)
