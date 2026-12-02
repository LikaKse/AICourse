"""Day23 experiment runner: vector, MMR, hybrid, rewrite, sensitivity."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

import settings
from evaluation import (
    apply_outcome,
    build_audit,
    compare_outcome,
    covered_groups,
    summarize_family,
)
from fusion import FusedItem, reciprocal_rank_fusion
from lexical_retrieval import LexicalIndex
from models import (
    EvidenceGroup,
    FactGroup,
    Question,
    RetrievalOutcome,
    ScoredChunk,
)
from query_rewrite import FakeRewriter, Rewriter
from rerank import mmr_rerank
from task21_reader import Task21Reader
from vector_retrieval import VectorRetriever


@dataclass
class ExperimentConfig:
    family: str = "both"
    top_k: int = 5
    raw_k: int = 20
    results_dir: Path = settings.RESULTS_DIR
    run_id: str | None = None
    mmr_lambda: float = settings.MMR_LAMBDA
    rrf_k: int = settings.RRF_K
    rrf_vector_weight: float = settings.RRF_VECTOR_WEIGHT
    rrf_lexical_weight: float = settings.RRF_LEXICAL_WEIGHT
    rewrite_provider: str = "fake"
    max_live_rewrites: int = settings.HARD_LIVE_REWRITE_LIMIT


class RunExists(RuntimeError):
    pass


def load_questions(path: Path) -> list[Question]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    result: list[Question] = []
    for item in payload["questions"]:
        result.append(
            Question(
                id=item["id"],
                category=item["category"],
                question=item["question"],
                expected_answer=item["expected_answer"],
                expected_source=item["expected_source"],
                expected_section=item["expected_section"],
                evidence_groups=tuple(
                    EvidenceGroup(
                        name=group["name"],
                        all_of=tuple(group.get("all_of", [])),
                        any_of=tuple(group.get("any_of", [])),
                    )
                    for group in item["evidence_groups"]
                ),
                required_facts=tuple(
                    FactGroup(
                        id=fact["id"],
                        all_of=tuple(fact.get("all_of", [])),
                        any_of=tuple(fact.get("any_of", [])),
                    )
                    for fact in item.get("required_facts", [])
                ),
                forbidden=tuple(item.get("forbidden", [])),
                retrieval_scope=item.get("retrieval_scope", "index"),
            )
        )
    return result


def _run_dir(results_dir: Path, run_id: str | None) -> Path:
    rid = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = results_dir / f"run_{rid}"
    if path.exists():
        raise RunExists(f"Run уже существует, перезапись запрещена: {path}")
    return path


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


def _union_keys(vector: list[ScoredChunk], lexical: list[ScoredChunk]) -> set[tuple[str, int, int]]:
    return {
        (item.chunk.source, item.chunk.char_start, item.chunk.char_end)
        for item in vector + lexical
    }


def _finalize_ranks(items: list[ScoredChunk]) -> list[ScoredChunk]:
    for rank, item in enumerate(items, start=1):
        item.final_rank = rank
        item.decision = "selected"
        item.reason = item.reason or "final_top_k"
    return items


def _make_outcome(
    question: Question,
    family: str,
    strategy: str,
    index_id: str,
    original_query: str,
    rewritten_query: str | None,
    vector: list[ScoredChunk],
    lexical: list[ScoredChunk],
    final: list[ScoredChunk],
    *,
    threshold_retained: set[tuple[str, int, int]] | None = None,
) -> RetrievalOutcome:
    final = _finalize_ranks(final)
    audit = build_audit(
        question,
        vector=vector,
        lexical=lexical,
        final=final,
        strategy=strategy,
        threshold_retained=threshold_retained,
    )
    outcome = RetrievalOutcome(
        question_id=question.id,
        family=family,
        strategy=strategy,
        index_id=index_id,
        original_query=original_query,
        rewritten_query=rewritten_query,
        candidates=vector + lexical,
        final=final,
        audit=audit,
        candidates_before=len(_union_keys(vector, lexical)),
        candidates_after=len(final),
    )
    return apply_outcome(question, outcome, top_k=settings.TOP_K)


def _fused_to_scored(items: list[FusedItem]) -> list[ScoredChunk]:
    return [item.chunk for item in items]


def _metric_delta(new: dict[str, Any], old: dict[str, Any]) -> dict[str, float]:
    return {
        key: round(float(new[key]) - float(old[key]), 6)
        for key in ("hit_at_1", "hit_at_3", "hit_at_5", "mrr")
    }


def _threshold_retained(
    vector: list[ScoredChunk], rule: str
) -> tuple[list[ScoredChunk], set[tuple[str, int, int]]]:
    if not vector:
        return [], set()
    top = vector[0].vector_score or 0.0
    if rule == "absolute_0.55":
        threshold = 0.55
    elif rule == "absolute_0.65":
        threshold = 0.65
    elif rule.startswith("top1_minus_"):
        threshold = top - float(rule.split("_")[-1])
    else:
        raise ValueError(rule)
    retained = [item for item in vector if (item.vector_score or 0.0) >= threshold]
    keys = {(item.chunk.source, item.chunk.char_start, item.chunk.char_end) for item in retained}
    return retained, keys


def run_experiment(
    *,
    questions: list[Question],
    extra_questions: list[Question],
    reader: Task21Reader,
    embedder,
    rewriter: Rewriter,
    config: ExperimentConfig,
    results_dir: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    results_dir = results_dir or config.results_dir
    run_dir = _run_dir(results_dir, config.run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    families = ("fixed", "structural") if config.family == "both" else (config.family,)
    vector = VectorRetriever(reader, embedder)
    lexical_indexes = {
        family: LexicalIndex(vector.data(family).chunks, k1=settings.BM25_K1, b=settings.BM25_B)
        for family in families
    }
    rewrites = {q.id: rewriter.rewrite(q) for q in questions + extra_questions}
    outcomes: dict[str, dict[str, dict[str, RetrievalOutcome]]] = {
        family: {} for family in families
    }
    query_records: list[dict] = []
    audit_rows: list[dict] = []

    for family in families:
        index_id = vector.data(family).active.index_id
        for question in questions:
            rewrite = rewrites[question.id]
            original = question.question
            vector_orig = vector.candidates(original, family, raw_k=config.raw_k)
            vector_rew = vector.candidates(rewrite.rewritten, family, raw_k=config.raw_k)
            lexical_orig = lexical_indexes[family].search(original, raw_k=config.raw_k)
            lexical_rew = lexical_indexes[family].search(rewrite.rewritten, raw_k=config.raw_k)
            qvec_orig = vector.query_vector(original)
            qvec_rew = vector.query_vector(rewrite.rewritten)

            strategies = {
                "A": _make_outcome(
                    question, family, "A", index_id, original, None,
                    vector_orig, [], vector_orig[: config.top_k],
                ),
                "A-R": _make_outcome(
                    question, family, "A-R", index_id, original, rewrite.rewritten,
                    vector_rew, [], vector_rew[: config.top_k],
                ),
                "B": _make_outcome(
                    question, family, "B", index_id, original, None,
                    vector_orig, [],
                    mmr_rerank(
                        vector_orig, qvec_orig, top_k=config.top_k, lambda_=config.mmr_lambda
                    ),
                ),
            }
            fused_orig = reciprocal_rank_fusion(
                vector_orig,
                lexical_orig,
                k=config.rrf_k,
                vector_weight=config.rrf_vector_weight,
                lexical_weight=config.rrf_lexical_weight,
                top_k=config.top_k,
            )
            fused_rew = reciprocal_rank_fusion(
                vector_rew,
                lexical_rew,
                k=config.rrf_k,
                vector_weight=config.rrf_vector_weight,
                lexical_weight=config.rrf_lexical_weight,
                top_k=config.top_k,
            )
            strategies["C"] = _make_outcome(
                question, family, "C", index_id, original, None,
                vector_orig, lexical_orig, _fused_to_scored(fused_orig[: config.top_k]),
            )
            strategies["D"] = _make_outcome(
                question, family, "D", index_id, original, rewrite.rewritten,
                vector_rew, lexical_rew, _fused_to_scored(fused_rew[: config.top_k]),
            )
            for name, outcome in strategies.items():
                outcomes[family].setdefault(name, {})[question.id] = outcome
            query_records.append({
                "question_id": question.id,
                "family": family,
                "original": original,
                "rewritten": rewrite.rewritten,
                "rewrite_provider": rewrite.provider,
                "rewrite_rules": list(rewrite.rules),
                "rewrite_error": rewrite.error,
            })

        baseline = outcomes[family]["A"]
        for strategy, by_id in outcomes[family].items():
            for question_id, outcome in by_id.items():
                if strategy == "A":
                    outcome.comparison_to_a = None
                else:
                    outcome.comparison_to_a = compare_outcome(baseline[question_id], outcome)

    # Build audit only after comparison_to_a has been populated.
    audit_rows = [
        outcome.to_dict()
        for family in families
        for strategy in ("A", "A-R", "B", "C", "D")
        for outcome in outcomes[family][strategy].values()
    ]

    # Rewrite ablation and main summary.
    summary: dict[str, Any] = {"main": {}, "rewrite_ablation": {}, "q11": {}, "threshold_sensitivity": {},
                               "mmr_sensitivity": {}, "rrf_sensitivity": {},
                               "aliases": {"A-O": "A", "A-R": "A-R", "C-O": "C", "C-R": "D"}}
    for family in families:
        family_summary = {}
        for strategy in ("A", "A-R", "B", "C", "D"):
            family_summary[strategy] = summarize_family(
                list(outcomes[family][strategy].values()),
                baseline=outcomes[family]["A"],
            )
        summary["main"][family] = family_summary
        summary["rewrite_ablation"][family] = {
            "vector": {
                "original": family_summary["A"],
                "rewritten": family_summary["A-R"],
            },
            "hybrid": {
                "original": family_summary["C"],
                "rewritten": family_summary["D"],
            },
            "rewrite_delta_vector": _metric_delta(family_summary["A-R"], family_summary["A"]),
            "rewrite_delta_hybrid": _metric_delta(family_summary["D"], family_summary["C"]),
            "fusion_delta_original": _metric_delta(family_summary["C"], family_summary["A"]),
            "fusion_delta_rewritten": _metric_delta(family_summary["D"], family_summary["A-R"]),
            "direction": {
                "rewrite": "rewritten - original",
                "fusion": "hybrid - vector",
            },
        }

    # Q11 stress test, separate from main 10.
    for family in families:
        index_id = vector.data(family).active.index_id
        q11_rows = []
        for question in extra_questions:
            vector_orig = vector.candidates(question.question, family, raw_k=config.raw_k)
            lexical_orig = lexical_indexes[family].search(question.question, raw_k=config.raw_k)
            fused = reciprocal_rank_fusion(
                vector_orig, lexical_orig, k=config.rrf_k,
                vector_weight=config.rrf_vector_weight,
                lexical_weight=config.rrf_lexical_weight,
                top_k=config.top_k,
            )
            strategies = {
                "vector": _make_outcome(
                    question, family, "Q11_vector", index_id, question.question, None,
                    vector_orig, [], vector_orig[: config.top_k],
                ),
                "lexical": _make_outcome(
                    question, family, "Q11_lexical", index_id, question.question, None,
                    [], lexical_orig, lexical_orig[: config.top_k],
                ),
                "hybrid": _make_outcome(
                    question, family, "Q11_hybrid", index_id, question.question, None,
                    vector_orig, lexical_orig, _fused_to_scored(fused[: config.top_k]),
                ),
            }
            q11_rows.append({
                "question_id": question.id,
                "family": family,
                "strategies": {name: outcome.to_dict() for name, outcome in strategies.items()},
            })
        summary["q11"][family] = q11_rows

    # Threshold sensitivity top-1/3/5 only; not main B.
    for family in families:
        index_id = vector.data(family).active.index_id
        family_threshold = {}
        for rule in settings.THRESHOLD_RULES:
            rule_outcomes = []
            raw_counts = []
            unique_counts = []
            retained_raw_counts = []
            retained_counts = []
            final_counts = []
            per_question = {}
            for question in questions:
                raw_candidates, unique_candidates = vector.candidate_stages(
                    question.question, family, raw_k=config.raw_k
                )
                retained_raw, _ = _threshold_retained(raw_candidates, rule)
                retained, retained_keys = _threshold_retained(unique_candidates, rule)
                final = retained[: config.top_k]
                outcome = _make_outcome(
                    question, family, f"threshold_{rule}", index_id, question.question, None,
                    unique_candidates, [], final, threshold_retained=retained_keys,
                )
                rule_outcomes.append(outcome)
                raw_counts.append(len(raw_candidates))
                unique_counts.append(len(unique_candidates))
                retained_raw_counts.append(len(retained_raw))
                retained_counts.append(len(retained))
                final_counts.append(len(final))
                per_question[question.id] = {
                    "raw": len(raw_candidates),
                    "unique": len(unique_candidates),
                    "retained_raw": len(retained_raw),
                    "retained_unique": len(retained),
                    "final": len(final),
                }
            ranks = [item.rank_complete for item in rule_outcomes]
            family_threshold[rule] = {
                "raw_avg": round(sum(raw_counts) / len(raw_counts), 3),
                "raw_min": min(raw_counts),
                "raw_max": max(raw_counts),
                "unique_avg": round(sum(unique_counts) / len(unique_counts), 3),
                "unique_min": min(unique_counts),
                "unique_max": max(unique_counts),
                "retained_raw_avg": round(sum(retained_raw_counts) / len(retained_raw_counts), 3),
                "retained_raw_min": min(retained_raw_counts),
                "retained_raw_max": max(retained_raw_counts),
                "retained_avg": round(sum(retained_counts) / len(retained_counts), 3),
                "retained_min": min(retained_counts),
                "retained_max": max(retained_counts),
                "final_avg": round(sum(final_counts) / len(final_counts), 3),
                "final_min": min(final_counts),
                "final_max": max(final_counts),
                "per_question": per_question,
                "hit@1": round(sum(1 for rank in ranks if rank == 1) / len(ranks), 6),
                "hit@3": round(sum(1 for rank in ranks if rank is not None and rank <= 3) / len(ranks), 6),
                "hit@5": round(sum(1 for rank in ranks if rank is not None and rank <= 5) / len(ranks), 6),
                "mrr": round(sum(1 / rank for rank in ranks if rank is not None) / len(ranks), 6),
                "avg_irrelevant": round(sum(item.irrelevant_count for item in rule_outcomes) / len(rule_outcomes), 3),
            }
        summary["threshold_sensitivity"][family] = family_threshold

    # MMR lambda sensitivity.
    for family in families:
        index_id = vector.data(family).active.index_id
        family_mmr = {}
        for lambda_ in settings.MMR_LAMBDAS:
            mmr_outcomes = []
            for question in questions:
                original = question.question
                vector_orig = vector.candidates(original, family, raw_k=config.raw_k)
                qvec = vector.query_vector(original)
                final = mmr_rerank(vector_orig, qvec, top_k=config.top_k, lambda_=lambda_)
                outcome = _make_outcome(
                    question, family, f"mmr_{lambda_}", index_id, original, None,
                    vector_orig, [], final,
                )
                mmr_outcomes.append(outcome)
            ranks = [item.rank_complete for item in mmr_outcomes]
            family_mmr[str(lambda_)] = {
                "hit@1": round(sum(1 for rank in ranks if rank == 1) / len(ranks), 6),
                "hit@3": round(sum(1 for rank in ranks if rank is not None and rank <= 3) / len(ranks), 6),
                "hit@5": round(sum(1 for rank in ranks if rank is not None and rank <= 5) / len(ranks), 6),
                "mrr": round(sum(1 / rank for rank in ranks if rank is not None) / len(ranks), 6),
            }
        summary["mmr_sensitivity"][family] = family_mmr

    # RRF lexical weight sensitivity.
    for family in families:
        index_id = vector.data(family).active.index_id
        family_rrf = {}
        for weight in settings.RRF_LEXICAL_WEIGHTS:
            rrf_outcomes = []
            for question in questions:
                original = question.question
                vector_orig = vector.candidates(original, family, raw_k=config.raw_k)
                lexical_orig = lexical_indexes[family].search(original, raw_k=config.raw_k)
                fused = reciprocal_rank_fusion(
                    vector_orig, lexical_orig, k=config.rrf_k,
                    vector_weight=config.rrf_vector_weight, lexical_weight=weight,
                    top_k=config.top_k,
                )
                outcome = _make_outcome(
                    question, family, f"rrf_w{weight}", index_id, original, None,
                    vector_orig, lexical_orig, _fused_to_scored(fused[: config.top_k]),
                )
                rrf_outcomes.append(outcome)
            ranks = [item.rank_complete for item in rrf_outcomes]
            family_rrf[str(weight)] = {
                "hit@1": round(sum(1 for rank in ranks if rank == 1) / len(ranks), 6),
                "hit@3": round(sum(1 for rank in ranks if rank is not None and rank <= 3) / len(ranks), 6),
                "hit@5": round(sum(1 for rank in ranks if rank is not None and rank <= 5) / len(ranks), 6),
                "mrr": round(sum(1 / rank for rank in ranks if rank is not None) / len(ranks), 6),
            }
        summary["rrf_sensitivity"][family] = family_rrf

    active_info = {
        family: {
            "index_id": vector.data(family).active.index_id,
            "build_fingerprint": vector.data(family).active.build_fingerprint,
            "chunk_count": vector.data(family).active.chunk_count,
        }
        for family in families
    }
    config_payload = {
        "schema_version": settings.SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_dir.name,
        "family": config.family,
        "top_k": config.top_k,
        "raw_k": config.raw_k,
        "model": settings.MODEL_NAME,
        "model_revision": settings.MODEL_REVISION,
        "rrf_k": config.rrf_k,
        "rrf_vector_weight": config.rrf_vector_weight,
        "rrf_lexical_weight": config.rrf_lexical_weight,
        "mmr_lambda": config.mmr_lambda,
        "bm25": {"k1": settings.BM25_K1, "b": settings.BM25_B},
        "rewrite_provider": config.rewrite_provider,
        "rewrite_version": settings.FAKE_REWRITE_VERSION if config.rewrite_provider == "fake" else settings.REWRITE_PROMPT_VERSION,
        "planned_rewrite_requests": len(questions) + len(extra_questions),
        "used_rewrite_requests": len(rewrites),
        "db_sha256": reader.sha256(),
        "active_indices": active_info,
        "dataset_sha256": hashlib.sha256(settings.DATASET_PATH.read_bytes()).hexdigest(),
        "extra_dataset_sha256": hashlib.sha256(settings.DATASET_EXTRA_PATH.read_bytes()).hexdigest(),
    }
    _write_json(run_dir / "config.json", config_payload)
    (run_dir / "queries.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in query_records) + "\n",
        encoding="utf-8",
    )
    _write_jsonl(run_dir / "audit_all.jsonl", audit_rows)
    for strategy in ("A", "A-R", "B", "C", "D"):
        _write_jsonl(
            run_dir / f"retrieval_{strategy}.jsonl",
            [
                {
                    "question_id": qid,
                    "family": family,
                    **outcome.to_dict(),
                }
                for family in families
                for qid, outcome in outcomes[family][strategy].items()
            ],
        )
    _write_json(run_dir / "summary.json", summary)
    _write_json(run_dir / "q11_stress.json", summary["q11"])
    _write_json(run_dir / "threshold_sensitivity.json", summary["threshold_sensitivity"])
    _write_json(run_dir / "mmr_sensitivity.json", summary["mmr_sensitivity"])
    _write_json(run_dir / "rrf_sensitivity.json", summary["rrf_sensitivity"])
    _write_json(run_dir / "rewrite_ablation.json", summary["rewrite_ablation"])
    (run_dir / "report.md").write_text(render_report(summary, config_payload), encoding="utf-8")
    return run_dir, summary


def render_report(summary: dict[str, Any], config: dict[str, Any]) -> str:
    lines = [
        "# Day 23 retrieval report",
        "",
        "## Config",
        "",
        f"- family: `{config['family']}`",
        f"- raw_k / top_k: `{config['raw_k']}` / `{config['top_k']}`",
        f"- RRF k / weights: `{config['rrf_k']}` / `{config['rrf_vector_weight']}:{config['rrf_lexical_weight']}`",
        f"- MMR lambda: `{config['mmr_lambda']}`",
        f"- rewrite: `{config['rewrite_provider']}`",
        "",
        "## Main matrix",
        "",
        "| index | strategy | hit@1 | hit@3 | hit@5 | MRR | hit_count | avg_context | avg_irrelevant | before | after | improved | worsened | unchanged |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for family, strategies in summary["main"].items():
        for strategy in ("A", "A-R", "B", "C", "D"):
            item = strategies[strategy]
            lines.append(
                f"| {family} | {strategy} | {item['hit_at_1']} | {item['hit_at_3']} | "
                f"{item['hit_at_5']} | {item['mrr']} | {item['hit_count']} | "
                f"{item['avg_context_chunks']} | {item['avg_irrelevant']} | "
                f"{item['avg_candidates_before']} | {item['avg_candidates_after']} | "
                f"{item['improved']} | {item['worsened']} | {item['unchanged']} |"
            )
    lines += [
        "",
        "## Rewrite ablation",
        "",
        "| index | vector original hit@5 | vector rewritten hit@5 | hybrid original hit@5 | hybrid rewritten hit@5 |",
        "|---|---:|---:|---:|---:|",
    ]
    for family, item in summary["rewrite_ablation"].items():
        lines.append(
            f"| {family} | {item['vector']['original']['hit_at_5']} | "
            f"{item['vector']['rewritten']['hit_at_5']} | "
            f"{item['hybrid']['original']['hit_at_5']} | "
            f"{item['hybrid']['rewritten']['hit_at_5']} |"
        )
    lines += [
        "",
        "## Threshold sensitivity",
        "",
        "| index | rule | raw avg/range | unique avg/range | retained raw avg/range | retained unique avg/range | final avg/range | hit@5 | MRR | avg_irrelevant |",
        "|---|---|---|---|---|---|---|---:|---:|---:|",
    ]
    for family, rules in summary["threshold_sensitivity"].items():
        for rule, item in rules.items():
            lines.append(
                f"| {family} | {rule} | {item['raw_avg']} ({item['raw_min']}–{item['raw_max']}) | "
                f"{item['unique_avg']} ({item['unique_min']}–{item['unique_max']}) | "
                f"{item['retained_raw_avg']} ({item['retained_raw_min']}–{item['retained_raw_max']}) | "
                f"{item['retained_avg']} ({item['retained_min']}–{item['retained_max']}) | "
                f"{item['final_avg']} ({item['final_min']}–{item['final_max']}) | "
                f"{item['hit@5']} | {item['mrr']} | {item['avg_irrelevant']} |"
            )
    lines += [
        "",
        "## Q11 version stress (separate)",
        "",
    ]
    for family, rows in summary["q11"].items():
        for row in rows:
            for name, item in row["strategies"].items():
                lines.append(
                    f"- {family}/{name}/{row['question_id']}: "
                    f"hit={item['evidence']['evidence_hit']}, rank={item['evidence']['rank_complete']}, "
                    f"irrelevant={item['relevance']['irrelevant']}"
                )
    lines += [
        "",
        "## Notes",
        "",
        "- MMR is diversity reranking, not a relevance filter.",
        "- Hit@k requires all evidence groups, not only expected source.",
        "- Threshold variants are sensitivity analysis only.",
        "- Q11 is not part of the main 10.",
        "",
    ]
    return "\n".join(lines)
