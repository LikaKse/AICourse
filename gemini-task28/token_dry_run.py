#!/usr/bin/env python3
"""M2 token dry run: real ChatML + real llama-tokenize, no generation.

Читает retrieval.json, для каждого вопроса и варианта top1/top3/top5 при
context 1024/2048 считает фактический размер prompt. Чанки не обрезаются.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import settings
from context_manager import ContextManager
from datasets import load_bundle
from llama_tokenizer import LlamaTokenizer, TokenizerError
from metrics import preserved_groups, retrieval_metrics
from models import ContextItem, RetrievedChunk, SourceChunk
from prompts import format_evidence
from task21_reader import sha256_file


class DryRunError(RuntimeError):
    pass


def _chunk_from_payload(item: dict) -> SourceChunk:
    return SourceChunk(
        chunk_id=item["chunk_id"],
        document_id=item["document_id"],
        source=item["source"],
        title=item["title"],
        format=item["format"],
        section=item["section"],
        section_path=tuple(item.get("section_path", [])),
        chunk_type=item["chunk_type"],
        text=item["text"],
        context_header=item.get("context_header", ""),
        char_start=int(item["char_start"]),
        char_end=int(item["char_end"]),
        line_start=int(item["line_start"]),
        line_end=int(item["line_end"]),
        token_count=int(item["token_count"]),
        token_limit=int(item.get("token_limit", 508)),
        ordinal=int(item.get("ordinal", 0)),
    )


def _retrieved_from_payload(items: list[dict]) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            rank=int(item["rank"]),
            score=float(item["score"]),
            chunk=_chunk_from_payload(item),
        )
        for item in items
    ]


def _dropped_tokens(
    tokenizer: LlamaTokenizer,
    included_count: int,
    dropped: list[RetrievedChunk],
) -> int:
    total = 0
    for index, item in enumerate(dropped):
        context_item = ContextItem(
            label=f"S{included_count + index + 1}",
            rank=item.rank,
            score=item.score,
            chunk=item.chunk,
        )
        total += tokenizer.count(format_evidence(context_item))
    return total


def _plan(
    *,
    tokenizer: LlamaTokenizer,
    manager: ContextManager,
    question_text: str,
    retrieved: list[RetrievedChunk],
    top_k: int,
    context_size: int,
    question,
) -> dict:
    selected = manager.select(question_text, retrieved, top_k=top_k)
    included_retrieved = [
        RetrievedChunk(rank=item.rank, score=item.score, chunk=item.chunk)
        for item in selected.included
    ]
    dropped_tokens = _dropped_tokens(
        tokenizer, len(selected.included), list(selected.dropped)
    )
    if question is not None:
        metrics = retrieval_metrics(question, retrieved)
        evidence_groups = preserved_groups(question.evidence_groups, included_retrieved)
        fact_groups = preserved_groups(question.required_facts, included_retrieved)
        lost_groups = [name for name, ok in evidence_groups.items() if not ok]
        lost_facts = [name for name, ok in fact_groups.items() if not ok]
        can_preserve = all(evidence_groups.values()) and all(fact_groups.values())
    else:
        metrics = None
        evidence_groups = None
        fact_groups = None
        lost_groups = None
        lost_facts = None
        can_preserve = None
    return {
        "question_id": question.id if question is not None else None,
        "top_k": top_k,
        "context_size": context_size,
        "requested_chunks": top_k,
        "included_chunks": len(selected.included),
        "dropped_chunks": len(selected.dropped),
        "included_chunk_ids": [item.chunk.chunk_id for item in selected.included],
        "dropped_chunk_ids": [item.chunk.chunk_id for item in selected.dropped],
        "dropped_tokens": dropped_tokens,
        "prompt_tokens": selected.prompt_tokens,
        "evidence_tokens": selected.evidence_tokens,
        "evidence_budget": selected.budget.evidence_budget,
        "fixed_prompt_tokens": selected.budget.fixed_prompt_tokens,
        "output_reserve": selected.budget.output_reserve,
        "context_overflow": selected.context_overflow,
        "truncated": selected.truncated,
        "retrieval_hit_at_1": None if metrics is None else metrics["hit_at_1"],
        "retrieval_hit_at_5": None if metrics is None else metrics["hit_at_5"],
        "rank_complete": None if metrics is None else metrics["rank_complete"],
        "evidence_groups_preserved": evidence_groups,
        "fact_groups_preserved": fact_groups,
        "lost_evidence_groups": lost_groups,
        "lost_fact_ids": lost_facts,
        "can_preserve_all_evidence": can_preserve,
        "could_lose_correct_answer": (
            None if can_preserve is None else not can_preserve
        ),
    }


def _summary(rows: list[dict], contexts: tuple[int, ...], variants: tuple[int, ...]) -> dict:
    by_condition: dict[str, dict] = {}
    for context in contexts:
        for top_k in variants:
            subset = [
                item
                for item in rows
                if item["context_size"] == context and item["top_k"] == top_k
            ]
            control = [item for item in subset if item["question_set"] == "control"]
            traps = [item for item in subset if item["question_set"] == "trap"]
            by_condition[f"{context}/top{top_k}"] = {
                "context_size": context,
                "top_k": top_k,
                "total": len(subset),
                "fit": sum(1 for item in subset if not item["context_overflow"]),
                "overflow": sum(1 for item in subset if item["context_overflow"]),
                "truncated": sum(1 for item in subset if item["truncated"]),
                "control_fit": sum(
                    1 for item in control if not item["context_overflow"]
                ),
                "trap_fit": sum(1 for item in traps if not item["context_overflow"]),
                "dropped_tokens": sum(item["dropped_tokens"] for item in subset),
                "prompt_tokens_min": min(
                    (item["prompt_tokens"] for item in subset), default=None
                ),
                "prompt_tokens_max": max(
                    (item["prompt_tokens"] for item in subset), default=None
                ),
                "lost_control_questions": [
                    item["question_id"]
                    for item in control
                    if item["could_lose_correct_answer"]
                ],
            }
    overflow_questions = sorted(
        {item["question_id"] for item in rows if item["context_overflow"]}
    )
    lost_questions = sorted(
        {item["question_id"] for item in rows if item["could_lose_correct_answer"]}
    )
    return {
        "by_condition": by_condition,
        "overflow_questions": overflow_questions,
        "could_lose_correct_answer_questions": lost_questions,
    }


def _report(summary: dict, run_id: str) -> str:
    lines = [
        "# Day28 M2 — retrieval + token dry run",
        "",
        f"Run: `{run_id}`",
        "",
        "## Conditions",
        "",
        "| context/top-k | fit | overflow | truncated | dropped tokens | prompt min/max |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, item in summary["by_condition"].items():
        lines.append(
            f"| {name} | {item['fit']}/{item['total']} | {item['overflow']} | "
            f"{item['truncated']} | {item['dropped_tokens']} | "
            f"{item['prompt_tokens_min']}/{item['prompt_tokens_max']} |"
        )
    lines += [
        "",
        "## Overflow questions",
        "",
        "- " + (", ".join(summary["overflow_questions"]) or "none"),
        "",
        "## Questions that can lose evidence / correct answer",
        "",
        "- " + (", ".join(summary["could_lose_correct_answer_questions"]) or "none"),
        "",
        "## Notes",
        "",
        "- Token counts are measured by the pinned `llama-tokenize` with `-m -f --ids`.",
        "- Whole chunks only; no mid-chunk truncation.",
        "- No Qwen generation or llama-cli was run.",
        "",
    ]
    return "\n".join(lines)


def run(run_id: str) -> Path:
    run_dir = settings.RESULTS_DIR / run_id
    retrieval_path = run_dir / "retrieval.json"
    if not retrieval_path.is_file():
        raise DryRunError(f"retrieval.json not found: {retrieval_path}")
    if (run_dir / "token_accounting.json").exists():
        raise DryRunError(f"token results already exist: {run_dir}")
    payload = json.loads(retrieval_path.read_text(encoding="utf-8"))
    if payload["db_sha256_before"] != settings.EXPECTED_DB_SHA256:
        raise DryRunError("retrieval DB SHA does not match expected")
    bundle = load_bundle()
    control_by_id = {item.id: item for item in bundle.control}
    db_sha_before = sha256_file(settings.TASK21_DB)
    tokenizer = LlamaTokenizer(work_dir=run_dir)
    rows: list[dict] = []
    for question_payload in payload["questions"]:
        retrieved = _retrieved_from_payload(question_payload["top20"])
        question = control_by_id.get(question_payload["question_id"])
        for context_size in settings.M2_CONTEXTS:
            manager = ContextManager(
                tokenizer=tokenizer,
                context_size=context_size,
                max_output_tokens=settings.M2_MAX_OUTPUT_TOKENS,
                safety_margin=settings.M2_SAFETY_MARGIN,
            )
            for top_k in settings.M2_TOP_VARIANTS:
                plan = _plan(
                    tokenizer=tokenizer,
                    manager=manager,
                    question_text=question_payload["question"],
                    retrieved=retrieved,
                    top_k=top_k,
                    context_size=context_size,
                    question=question,
                )
                plan["question_set"] = question_payload["question_set"]
                plan["question"] = question_payload["question"]
                rows.append(plan)
    db_sha_after = sha256_file(settings.TASK21_DB)
    if db_sha_after != db_sha_before:
        raise DryRunError("Day21 DB SHA changed during token dry run")
    result = {
        "schema_version": "day28-m2-token-accounting",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db_sha256_before": db_sha_before,
        "db_sha256_after": db_sha_after,
        "model_path": str(settings.TASK27_MODEL),
        "model_sha256": settings.TASK27_MODEL_SHA256,
        "tokenizer_path": str(settings.LLAMA_TOKENIZE),
        "tokenizer_sha256": settings.LLAMA_TOKENIZE_SHA256,
        "contexts": list(settings.M2_CONTEXTS),
        "top_variants": list(settings.M2_TOP_VARIANTS),
        "max_output_tokens": settings.M2_MAX_OUTPUT_TOKENS,
        "safety_margin": settings.M2_SAFETY_MARGIN,
        "tokenizer_calls": tokenizer.calls,
        "plans": rows,
    }
    summary = _summary(
        rows, settings.M2_CONTEXTS, settings.M2_TOP_VARIANTS
    )
    (run_dir / "token_accounting.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "summary.json").write_text(
        json.dumps(
            {
                "schema_version": "day28-m2-summary",
                "run_id": run_id,
                "db_sha256": db_sha_before,
                "model_sha256": settings.TASK27_MODEL_SHA256,
                "tokenizer_sha256": settings.LLAMA_TOKENIZE_SHA256,
                "retrieval": payload["datasets"],
                "conditions": summary,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "report_m2.md").write_text(_report(summary, run_id), encoding="utf-8")
    (run_dir / "config_token.json").write_text(
        json.dumps(
            {
                "schema_version": "day28-m2-token-config",
                "run_id": run_id,
                "contexts": settings.M2_CONTEXTS,
                "top_variants": settings.M2_TOP_VARIANTS,
                "max_output_tokens": settings.M2_MAX_OUTPUT_TOKENS,
                "safety_margin": settings.M2_SAFETY_MARGIN,
                "model": settings.TASK27_MODEL_SHA256,
                "tokenizer": settings.LLAMA_TOKENIZE_SHA256,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day28 M2 token dry run")
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    try:
        run_dir = run(args.run_id)
    except (DryRunError, TokenizerError, OSError) as exc:
        print(f"[token] error: {exc}", file=sys.stderr)
        return 3
    print(f"[token] wrote {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
