"""CLI Дня 23: retrieval strategies over read-only Day21 indexes."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import settings
from experiment import ExperimentConfig, load_questions, run_experiment
from query_rewrite import FakeRewriter, GeminiRewriter
from task21_reader import Task21Reader, load_e5_embedder


def _active(reader: Task21Reader) -> dict:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day 23 retrieval comparison")
    parser.add_argument("--family", choices=("fixed", "structural", "both"), default="both")
    parser.add_argument("--top-k", type=int, default=settings.TOP_K)
    parser.add_argument("--raw-k", type=int, default=settings.RAW_K)
    parser.add_argument("--mmr-lambda", type=float, default=settings.MMR_LAMBDA)
    parser.add_argument("--rrf-k", type=int, default=settings.RRF_K)
    parser.add_argument("--rrf-vector-weight", type=float, default=settings.RRF_VECTOR_WEIGHT)
    parser.add_argument("--rrf-lexical-weight", type=float, default=settings.RRF_LEXICAL_WEIGHT)
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--dataset", type=Path, default=settings.DATASET_PATH)
    parser.add_argument("--extra-dataset", type=Path, default=settings.DATASET_EXTRA_PATH)
    parser.add_argument("--results-dir", type=Path, default=settings.RESULTS_DIR)
    parser.add_argument("--run-id")
    parser.add_argument("--rewrite-provider", choices=("fake", "live"), default="fake")
    parser.add_argument("--live", action="store_true", help="разрешить real rewrite")
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--max-live-rewrites", type=int, default=settings.HARD_LIVE_REWRITE_LIMIT)
    parser.add_argument("--estimate-only", action="store_true")
    args = parser.parse_args(argv)

    questions = load_questions(args.dataset)
    extra = load_questions(args.extra_dataset)
    planned_rewrites = len(questions) + len(extra)
    if args.rewrite_provider == "live":
        if not args.live or not args.allow_live:
            print("ERROR: live rewrite требует --live --allow-live; API не вызван.", file=sys.stderr)
            return 2
        if planned_rewrites > args.max_live_rewrites or args.max_live_rewrites > settings.HARD_LIVE_REWRITE_LIMIT:
            print("ERROR: превышен лимит live rewrite.", file=sys.stderr)
            return 2
    if args.max_live_rewrites > settings.HARD_LIVE_REWRITE_LIMIT:
        print("ERROR: max-live-rewrites выше hard limit.", file=sys.stderr)
        return 2

    reader = Task21Reader(args.db)
    try:
        if args.estimate_only:
            print(json.dumps({
                "family": args.family,
                "top_k": args.top_k,
                "raw_k": args.raw_k,
                "rewrite_provider": args.rewrite_provider,
                "planned_rewrites": planned_rewrites,
                "hard_live_rewrite_limit": settings.HARD_LIVE_REWRITE_LIMIT,
                "active_indices": _active(reader),
                "mmr_lambda": args.mmr_lambda,
                "rrf_k": args.rrf_k,
                "rrf_weights": [args.rrf_vector_weight, args.rrf_lexical_weight],
            }, ensure_ascii=False, indent=2))
            return 0
        embedder = load_e5_embedder(local_files_only=True)
        if args.rewrite_provider == "live":
            rewriter = GeminiRewriter(allow_live=args.allow_live)
        else:
            rewriter = FakeRewriter()
        config = ExperimentConfig(
            family=args.family,
            top_k=args.top_k,
            raw_k=args.raw_k,
            results_dir=args.results_dir,
            run_id=args.run_id,
            mmr_lambda=args.mmr_lambda,
            rrf_k=args.rrf_k,
            rrf_vector_weight=args.rrf_vector_weight,
            rrf_lexical_weight=args.rrf_lexical_weight,
            rewrite_provider=args.rewrite_provider,
            max_live_rewrites=args.max_live_rewrites,
        )
        run_dir, summary = run_experiment(
            questions=questions,
            extra_questions=extra,
            reader=reader,
            embedder=embedder,
            rewriter=rewriter,
            config=config,
        )
        print(json.dumps({
            "run_dir": str(run_dir),
            "rewrite_provider": args.rewrite_provider,
            "main": summary["main"],
            "q11": summary["q11"],
        }, ensure_ascii=False, indent=2))
        return 0
    finally:
        reader.close()


if __name__ == "__main__":
    raise SystemExit(main())
