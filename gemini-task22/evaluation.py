"""Независимая оценка retrieval и generation."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from models import (
    FactGroup,
    GenerationCheck,
    Question,
    QuestionResult,
    RetrievalResult,
)


def normalize_answer(text: str) -> str:
    text = text.casefold()
    text = re.sub(r"[`*_>#]+", " ", text)
    return " ".join(text.split())


def _group_passes(text: str, group: FactGroup) -> bool:
    if group.all_of and not all(normalize_answer(item) in text for item in group.all_of):
        return False
    if group.any_of and not any(normalize_answer(item) in text for item in group.any_of):
        return False
    return True


def evaluate_generation(question: Question, answer: str, *, llm_error: str | None = None) -> GenerationCheck:
    if llm_error:
        return GenerationCheck(status="llm_error", notes=[llm_error])
    normalized = normalize_answer(answer)
    if not normalized:
        return GenerationCheck(status="llm_error", notes=["empty answer"])
    forbidden_hits = [
        item for item in question.forbidden
        if normalize_answer(item) in normalized
    ]
    matched: list[str] = []
    failed: list[str] = []
    for group in question.required_facts:
        if _group_passes(normalized, group):
            matched.append(group.id)
        else:
            failed.append(group.id)
    notes: list[str] = []
    if any(normalize_answer(item) in normalized for item in question.manual_review_if):
        notes.append("manual review phrase")
    if forbidden_hits:
        status = "incorrect"
    elif not failed:
        status = "correct"
    elif matched:
        status = "manual_review"
    else:
        status = "incorrect"
    if notes and status == "correct":
        status = "manual_review"
    return GenerationCheck(
        status=status,
        matched_facts=matched,
        failed_facts=failed,
        forbidden_hits=forbidden_hits,
        notes=notes,
    )


def classify_error(
    *,
    mode: str,
    retrieval: RetrievalResult | None,
    generation: GenerationCheck,
) -> str:
    if generation.status == "llm_error":
        return "llm_error"
    if mode == "rag" and retrieval is not None and not retrieval.evidence_hit:
        return "retrieval_miss"
    if generation.status == "manual_review":
        return "manual_review"
    if generation.status == "correct":
        return "correct"
    return "generation_miss"


def citation_ok(mode: str, answer: str, retrieval: RetrievalResult | None) -> bool:
    if mode == "no-rag":
        return True
    if retrieval is None or not retrieval.chunks:
        return False
    labels = [f"[S{i}]" for i in range(1, len(retrieval.chunks) + 1)]
    return any(label in answer for label in labels)


def evaluate_result(question: Question, result: QuestionResult) -> QuestionResult:
    result.generation = evaluate_generation(
        question,
        result.answer,
        llm_error=result.llm.error,
    )
    result.citation_ok = citation_ok(result.mode, result.answer, result.retrieval)
    result.error_category = classify_error(
        mode=result.mode,
        retrieval=result.retrieval,
        generation=result.generation,
    )
    return result


def summarize(results: list[QuestionResult], *, planned_requests: int, used_requests: int) -> dict[str, Any]:
    by_mode: dict[str, Counter] = {"no-rag": Counter(), "rag": Counter()}
    error_counts = Counter()
    retrieval_by_family: dict[str, dict[str, Any]] = {}
    for item in results:
        by_mode[item.mode][item.error_category] += 1
        by_mode[item.mode]["total"] += 1
        error_counts[item.error_category] += 1
        if item.retrieval is not None:
            family_stats = retrieval_by_family.setdefault(
                item.family, {"total": 0, "hits": 0, "document_hits": 0, "ranks": []}
            )
            family_stats["total"] += 1
            family_stats["hits"] += int(item.retrieval.evidence_hit)
            family_stats["document_hits"] += int(item.retrieval.document_hit)
            family_stats["ranks"].append(item.retrieval.rank_complete)
    for stats in retrieval_by_family.values():
        hits = stats["hits"]
        total = stats["total"]
        ranks = [rank for rank in stats["ranks"] if rank]
        stats["hit_rate"] = round(hits / total, 6) if total else 0.0
        stats["document_hit_rate"] = round(stats["document_hits"] / total, 6) if total else 0.0
        stats["hit_at_1"] = round(sum(1 for rank in stats["ranks"] if rank == 1) / total, 6) if total else 0.0
        stats["hit_at_3"] = round(sum(1 for rank in stats["ranks"] if rank and rank <= 3) / total, 6) if total else 0.0
        stats["hit_at_5"] = round(sum(1 for rank in stats["ranks"] if rank and rank <= 5) / total, 6) if total else 0.0
        stats["mrr"] = round(sum(1.0 / rank for rank in ranks) / total, 6) if total and ranks else 0.0
        stats["ranks"] = ranks
    no_rag_correct = by_mode["no-rag"]["correct"]
    rag_correct = by_mode["rag"]["correct"]
    by_mode_errors = {
        mode: {
            "correct": counts["correct"],
            "retrieval_miss": counts["retrieval_miss"],
            "generation_miss": counts["generation_miss"],
            "manual_review": counts["manual_review"],
            "llm_error": counts["llm_error"],
        }
        for mode, counts in by_mode.items()
    }
    return {
        "questions": len({item.question_id for item in results}),
        "requests_planned": planned_requests,
        "requests_used": used_requests,
        "by_mode": {mode: dict(counts) for mode, counts in by_mode.items()},
        "by_mode_errors": by_mode_errors,
        "error_categories": dict(error_counts),
        "no_rag_correct": no_rag_correct,
        "rag_correct": rag_correct,
        "delta_correct": rag_correct - no_rag_correct,
        "retrieval": retrieval_by_family,
        "manual_review": error_counts["manual_review"],
        "llm_errors": error_counts["llm_error"],
        "retrieval_misses": error_counts["retrieval_miss"],
        "generation_misses": error_counts["generation_miss"],
    }


def render_report(summary: dict[str, Any], results: list[QuestionResult]) -> str:
    lines = [
        "# Day 22 RAG report",
        "",
        "## Summary",
        "",
        f"- questions: **{summary['questions']}**",
        f"- planned requests: **{summary['requests_planned']}**",
        f"- used requests: **{summary['requests_used']}**",
        f"- no-rag correct: **{summary['no_rag_correct']}**",
        f"- rag correct: **{summary['rag_correct']}**",
        f"- delta correct: **{summary['delta_correct']}**",
        f"- retrieval misses: **{summary['retrieval_misses']}**",
        f"- generation misses: **{summary['generation_misses']}**",
        f"- manual review: **{summary['manual_review']}**",
        f"- llm errors: **{summary['llm_errors']}**",
        "",
        "## Retrieval by family",
        "",
        "| family | hit rate | doc hit rate | hit@1 | hit@3 | hit@5 | MRR |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for family, stats in summary["retrieval"].items():
        lines.append(
            f"| {family} | {stats['hit_rate']} | {stats['document_hit_rate']} | "
            f"{stats['hit_at_1']} | {stats['hit_at_3']} | {stats['hit_at_5']} | {stats['mrr']} |"
        )
    lines += [
        "",
        "## Questions",
        "",
        "| id | mode | family | retrieval | rank | answer | error | citation |",
        "|---|---|---|---:|---:|---|---|---:|",
    ]
    for item in results:
        retrieval = "n/a" if item.retrieval is None else ("hit" if item.retrieval.evidence_hit else "miss")
        rank = "" if item.retrieval is None or item.retrieval.rank_complete is None else item.retrieval.rank_complete
        lines.append(
            f"| {item.question_id} | {item.mode} | {item.family} | {retrieval} | {rank} | "
            f"{item.generation.status} | {item.error_category} | {int(item.citation_ok)} |"
        )
    lines += [
        "",
        "## Notes",
        "",
        "- Retrieval hit requires expected source plus evidence anchors; document hit is diagnostic only.",
        "- Expected answers and evaluation criteria are never placed in prompts.",
        "- Q09 is a scripted generation miss; Q10 is a scripted partial answer for manual_review in the offline FakeLLM run.",
        "- No Gemini request was made while producing this offline report.",
        "",
    ]
    return "\n".join(lines)


def results_json(results: list[QuestionResult]) -> str:
    return json.dumps([item.to_dict() for item in results], ensure_ascii=False, indent=2)
