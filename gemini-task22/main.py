"""CLI Дня 22: offline FakeLLM по умолчанию, live только по явному разрешению."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import settings
from experiment import (
    ExperimentConfig,
    fake_llm_for,
    load_dataset,
    planned_requests,
    run_experiment,
)
from llm_client import FakeLLM, GeminiLLM, LiveBudget
from prompts import build_request
from retrieval import IndexRetriever
from task21_adapter import Task21Reader, load_e5_embedder


def _active_info(reader: Task21Reader) -> dict:
    return {
        family: {
            "index_id": active.index_id,
            "build_fingerprint": active.build_fingerprint,
            "chunk_count": active.chunk_count,
        }
        for family, active in (
            (family, reader.active(family)) for family in ("fixed", "structural")
        )
    }


def estimate_cost(questions, reader, embedder, *, mode, family, top_k) -> dict:
    families = ("fixed", "structural") if family == "both" else (family,)
    retriever = IndexRetriever(reader, embedder)
    input_chars = 0
    prompt_count = 0
    for question in questions:
        if mode in {"no-rag", "both"}:
            request = build_request(question, "no-rag", None)
            input_chars += len(request.system_instruction) + len(request.user_prompt)
            prompt_count += 1
        if mode in {"rag", "both"}:
            for fam in families:
                retrieval = retriever.retrieve(question, fam, top_k=top_k)
                request = build_request(question, "rag", retrieval.chunks)
                input_chars += len(request.system_instruction) + len(request.user_prompt)
                prompt_count += 1
    approx_input_tokens = max(1, input_chars // 4)
    max_output_tokens = prompt_count * settings.LLM_MAX_OUTPUT_TOKENS
    estimated_cost = (
        approx_input_tokens / 1_000_000 * settings.PRICING["input_per_1m"]
        + max_output_tokens / 1_000_000 * settings.PRICING["output_per_1m"]
    )
    return {
        "planned_requests": prompt_count,
        "approx_input_tokens": approx_input_tokens,
        "max_output_tokens": max_output_tokens,
        "estimated_cost_usd_max": round(estimated_cost, 6),
        "pricing": settings.PRICING,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day 22 RAG experiment")
    parser.add_argument("--mode", choices=("no-rag", "rag", "both"), default=settings.DEFAULT_MODE)
    parser.add_argument("--family", choices=("fixed", "structural", "both"), default=settings.DEFAULT_FAMILY)
    parser.add_argument("--top-k", type=int, default=settings.DEFAULT_TOP_K)
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--dataset", type=Path, default=settings.DATASET_PATH)
    parser.add_argument("--results-dir", type=Path, default=settings.RESULTS_DIR)
    parser.add_argument("--run-id")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--max-live-requests", type=int, default=settings.HARD_LIVE_REQUEST_LIMIT)
    parser.add_argument("--estimate-only", action="store_true")
    args = parser.parse_args(argv)

    questions = load_dataset(args.dataset)
    planned = planned_requests(args.mode, args.family, len(questions))
    if args.live and not args.allow_live:
        print("ERROR: --live требует --allow-live; live-запуск не начат.", file=sys.stderr)
        return 2
    if args.max_live_requests > settings.HARD_LIVE_REQUEST_LIMIT:
        print(f"ERROR: max-live-requests > {settings.HARD_LIVE_REQUEST_LIMIT}", file=sys.stderr)
        return 2
    if planned > args.max_live_requests:
        print(
            f"ERROR: planned_requests={planned} > max_live_requests={args.max_live_requests}",
            file=sys.stderr,
        )
        return 2

    reader = Task21Reader(args.db)
    try:
        embedder = load_e5_embedder(local_files_only=True)
        if args.estimate_only:
            estimate = estimate_cost(
                questions, reader, embedder,
                mode=args.mode, family=args.family, top_k=args.top_k,
            )
            print(json.dumps({
                "mode": args.mode,
                "family": args.family,
                "questions": len(questions),
                "planned_requests": planned,
                "hard_live_request_limit": settings.HARD_LIVE_REQUEST_LIMIT,
                "active_indices": _active_info(reader),
                "estimate": estimate,
            }, ensure_ascii=False, indent=2))
            return 0

        if args.live:
            budget = LiveBudget(planned, args.max_live_requests)
            print(json.dumps({
                "live": True,
                "model": settings.LLM_MODEL,
                "params": {
                    "temperature": settings.LLM_TEMPERATURE,
                    "top_p": settings.LLM_TOP_P,
                    "max_output_tokens": settings.LLM_MAX_OUTPUT_TOKENS,
                    "thinking_level": settings.LLM_THINKING_LEVEL,
                },
                "mode": args.mode,
                "family": args.family,
                "questions": len(questions),
                "planned_requests": planned,
                "hard_limit": args.max_live_requests,
                "active_indices": _active_info(reader),
            }, ensure_ascii=False, indent=2))
            llm = GeminiLLM(allow_live=args.allow_live, budget=budget)
            fake = False
        else:
            llm = fake_llm_for(questions)
            fake = True

        config = ExperimentConfig(
            mode=args.mode,
            family=args.family,
            top_k=args.top_k,
            results_dir=args.results_dir,
            run_id=args.run_id,
            fake_llm=fake,
            max_live_requests=args.max_live_requests,
        )
        run_dir, summary = run_experiment(
            questions=questions,
            reader=reader,
            embedder=embedder,
            llm=llm,
            config=config,
        )
        print(json.dumps({
            "run_dir": str(run_dir),
            "fake_llm": fake,
            "summary": summary,
        }, ensure_ascii=False, indent=2))
        return 0
    finally:
        reader.close()


if __name__ == "__main__":
    raise SystemExit(main())
