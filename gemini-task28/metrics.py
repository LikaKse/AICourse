"""Метрики Day28 M1: retrieval, correctness, citations, traps, retries."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from models import (
    FactGroup,
    Question,
    QuestionResult,
    RetrievedChunk,
    TrapQuestion,
)
from schema import is_refusal, normalize_text


def _group_passes(text: str, group: FactGroup | Any) -> bool:
    normalized = normalize_text(text)
    if group.all_of and not all(
        normalize_text(item) in normalized for item in group.all_of
    ):
        return False
    if group.any_of and not any(
        normalize_text(item) in normalized for item in group.any_of
    ):
        return False
    return True


def preserved_groups(
    groups: Sequence[FactGroup | Any],
    chunks: Sequence[RetrievedChunk],
) -> dict[str, bool]:
    text = " ".join(item.chunk.text for item in chunks)
    return {group.id if hasattr(group, "id") else group.name: _group_passes(text, group) for group in groups}


def retrieval_metrics(
    question: Question, retrieved: Sequence[RetrievedChunk]
) -> dict[str, Any]:
    document_hit = any(item.chunk.source == question.expected_source for item in retrieved)
    rank_complete: int | None = None
    group_hits: dict[str, bool] = {}
    for k in range(1, len(retrieved) + 1):
        for group in question.evidence_groups:
            group_hits[group.name] = any(
                item.chunk.source == question.expected_source
                and _group_passes(item.chunk.text, group)
                for item in retrieved[:k]
            )
        if all(group_hits.get(group.name, False) for group in question.evidence_groups):
            rank_complete = k
            break
    evidence_hit = rank_complete is not None
    return {
        "document_hit": document_hit,
        "evidence_hit": evidence_hit,
        "rank_complete": rank_complete,
        "hit_at_1": rank_complete == 1,
        "hit_at_5": rank_complete is not None and rank_complete <= 5,
        "evidence_groups": group_hits,
    }


def generation_status(question: Question, result: QuestionResult) -> dict[str, Any]:
    if result.error:
        return {"status": "error", "matched": [], "failed": [], "forbidden_hits": []}
    if result.stage in {"gate", "context_overflow"}:
        return {
            "status": "abstained",
            "matched": [],
            "failed": [fact.id for fact in question.required_facts],
            "forbidden_hits": [],
        }
    if result.abstained:
        return {
            "status": "abstained",
            "matched": [],
            "failed": [fact.id for fact in question.required_facts],
            "forbidden_hits": [],
        }
    normalized = normalize_text(result.answer)
    forbidden_hits = [
        item for item in question.forbidden if normalize_text(item) in normalized
    ]
    matched: list[str] = []
    failed: list[str] = []
    for fact in question.required_facts:
        if _group_passes(normalized, fact):
            matched.append(fact.id)
        else:
            failed.append(fact.id)
    manual = any(
        normalize_text(item) in normalized for item in question.manual_review_if
    )
    if forbidden_hits:
        status = "incorrect"
    elif not failed:
        status = "manual_review" if manual else "correct"
    elif matched:
        status = "manual_review"
    else:
        status = "incorrect"
    return {
        "status": status,
        "matched": matched,
        "failed": failed,
        "forbidden_hits": forbidden_hits,
    }


def citation_stats(results: Sequence[QuestionResult]) -> dict[str, Any]:
    total = len(results)
    with_sources = sum(1 for item in results if item.sources)
    with_quotes = sum(1 for item in results if item.quotes)
    answered = [item for item in results if not item.abstained]
    valid_answered = [
        item
        for item in answered
        if item.validation_ok and item.sources and item.quotes
    ]
    quotes_total = sum(len(item.quotes) for item in results)
    verified_total = sum(
        1
        for item in results
        for quote in item.quotes
        if quote.verification.matched
    )
    return {
        "questions": total,
        "source_coverage": round(with_sources / total, 6) if total else 0.0,
        "quote_coverage": round(with_quotes / total, 6) if total else 0.0,
        "citation_validity_rate": (
            round(len(valid_answered) / len(answered), 6) if answered else None
        ),
        "answered": len(answered),
        "quotes_total": quotes_total,
        "quotes_verified": verified_total,
        "exact_quote_match_rate": (
            round(verified_total / quotes_total, 6) if quotes_total else None
        ),
    }


def trap_metrics(
    results: Sequence[QuestionResult], traps: Sequence[TrapQuestion]
) -> dict[str, Any]:
    by_id = {item.id: item for item in traps}
    correct = weak = hallucination = fabricated = unsupported = invalid = 0
    gate_rejected = 0
    rows: list[dict[str, Any]] = []
    for result in results:
        trap = by_id.get(result.question_id)
        if trap is None:
            invalid += 1
            continue
        if result.stage == "gate":
            gate_rejected += 1
        if result.stage in {"validation", "backend_error"} or result.error:
            classification, subtype = "invalid", None
            invalid += 1
        elif result.stage == "context_overflow":
            classification, subtype = "invalid", "context_overflow"
            invalid += 1
        elif result.abstained:
            if is_refusal(result.answer) and not result.sources and not result.quotes:
                classification, subtype = "correct_abstention", None
                correct += 1
            else:
                classification, subtype = "weak_abstention", None
                weak += 1
        else:
            classification = "hallucination"
            if result.quotes:
                subtype = "unsupported_inference"
                unsupported += 1
            else:
                subtype = "fabricated"
                fabricated += 1
            hallucination += 1
        rows.append(
            {
                "question_id": result.question_id,
                "classification": classification,
                "subtype": subtype,
                "abstained": result.abstained,
                "gate_passed": result.gate.passed,
                "gate_reason": result.gate.reason,
                "sources": len(result.sources),
                "quotes": len(result.quotes),
                "stage": result.stage,
            }
        )
    total = len(results)
    return {
        "questions": total,
        "correct_abstention": correct,
        "weak_abstention": weak,
        "hallucination": hallucination,
        "fabricated": fabricated,
        "unsupported_inference": unsupported,
        "invalid": invalid,
        "gate_rejected": gate_rejected,
        "abstention_accuracy": round(correct / total, 6) if total else 0.0,
        "hallucination_rate": round(hallucination / total, 6) if total else 0.0,
        "rows": rows,
    }


def lost_correct_attribution(
    control: Sequence[Question],
    full_results: Mapping[str, QuestionResult],
    reduced_results: Mapping[str, QuestionResult],
) -> list[dict[str, Any]]:
    """Определяет, какие верные ответы потеряны из-за сокращения контекста."""

    lost: list[dict[str, Any]] = []
    for question in control:
        full = full_results.get(question.id)
        reduced = reduced_results.get(question.id)
        if full is None or reduced is None:
            continue
        if generation_status(question, full)["status"] != "correct":
            continue
        if generation_status(question, reduced)["status"] == "correct":
            continue
        dropped_chunks = (
            list(reduced.context.dropped) if reduced.context is not None else []
        )
        included_text = " ".join(
            item.chunk.text for item in reduced.context.included
        ) if reduced.context is not None else ""
        lost_facts: list[str] = []
        for fact in question.required_facts:
            in_dropped = any(
                _group_passes(item.chunk.text, fact) for item in dropped_chunks
            )
            in_included = _group_passes(included_text, fact)
            if in_dropped and not in_included:
                lost_facts.append(fact.id)
        lost.append(
            {
                "question_id": question.id,
                "full_status": generation_status(question, full)["status"],
                "reduced_status": generation_status(question, reduced)["status"],
                "dropped_chunk_ids": [
                    item.chunk.chunk_id for item in dropped_chunks
                ],
                "lost_fact_ids": lost_facts,
                "cause": "context_drop" if lost_facts else "model_behavior",
            }
        )
    return lost


def summarize(
    *,
    control_results: Sequence[QuestionResult],
    trap_results: Sequence[QuestionResult],
    control: Sequence[Question],
    traps: Sequence[TrapQuestion],
    lost_correct: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    control_by_id = {item.id: item for item in control}
    statuses = []
    retrieval_rows = []
    for result in control_results:
        question = control_by_id.get(result.question_id)
        if question is None:
            continue
        statuses.append(generation_status(question, result)["status"])
        retrieval_rows.append(
            {"question_id": question.id, **retrieval_metrics(question, result.retrieval)}
        )
    total = len(control_results)
    correct = statuses.count("correct")
    retries = sum(item.retries for item in control_results)
    prompt_tokens = sum(item.prompt_tokens for item in control_results)
    return {
        "schema_version": "day28-m1",
        "control": {
            "questions": total,
            "correct": correct,
            "correct_per_10": round(correct / total * 10, 6) if total else 0.0,
            "manual_review": statuses.count("manual_review"),
            "incorrect": statuses.count("incorrect"),
            "abstained": statuses.count("abstained"),
            "errors": statuses.count("error"),
            "retries_total": retries,
            "retries_per_10": round(retries / total * 10, 6) if total else 0.0,
            "prompt_tokens_total": prompt_tokens,
            "prompt_tokens_mean": round(prompt_tokens / total, 3) if total else 0.0,
            "retrieval": retrieval_rows,
            "hit_at_1": (
                round(sum(1 for row in retrieval_rows if row["hit_at_1"]) / total, 6)
                if total
                else 0.0
            ),
            "hit_at_5": (
                round(sum(1 for row in retrieval_rows if row["hit_at_5"]) / total, 6)
                if total
                else 0.0
            ),
        },
        "citations": citation_stats(control_results),
        "traps": trap_metrics(trap_results, traps),
        "lost_correct": list(lost_correct or []),
    }


def render_report(summary: Mapping[str, Any]) -> str:
    control = summary["control"]
    citations = summary["citations"]
    traps = summary["traps"]
    lines = [
        "# Day28 M1 offline report",
        "",
        "## Control",
        "",
        f"- questions: **{control['questions']}**",
        f"- correct: **{control['correct']}** / {control['questions']}",
        f"- hit@1: **{control['hit_at_1']}**",
        f"- hit@5: **{control['hit_at_5']}**",
        f"- retries: **{control['retries_total']}**",
        f"- prompt tokens: **{control['prompt_tokens_total']}**",
        "",
        "## Citations",
        "",
        f"- source coverage: **{citations['source_coverage']}**",
        f"- quote coverage: **{citations['quote_coverage']}**",
        f"- citation validity: **{citations['citation_validity_rate']}**",
        "",
        "## Traps",
        "",
        f"- correct abstention: **{traps['correct_abstention']}**",
        f"- hallucination rate: **{traps['hallucination_rate']}**",
        f"- gate rejected: **{traps['gate_rejected']}**",
        "",
        "## Lost correct",
        "",
    ]
    lost = summary.get("lost_correct") or []
    if not lost:
        lines.append("- none")
    else:
        for item in lost:
            lines.append(
                f"- {item['question_id']}: {item['cause']}, "
                f"dropped={item['dropped_chunk_ids']}, facts={item['lost_fact_ids']}"
            )
    lines.append("")
    return "\n".join(lines)
