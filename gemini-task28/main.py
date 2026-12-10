#!/usr/bin/env python3
"""Day28 M1 CLI: offline preflight и context plan.

Никакие модели, embeddings и API не запускаются.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TextIO

import settings
from context_manager import ContextManager
from datasets import DatasetBundle, load_bundle
from models import Question
from retrieval import LexicalRetriever
from task21_reader import Task21Reader, Task21ReadError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="task28",
        description="Day28 M1 offline RAG skeleton (no models)",
    )
    parser.add_argument("--preflight", action="store_true", help="read-only DB/dataset checks")
    parser.add_argument("--dry-run", action="store_true", help="build a context plan, no LLM")
    parser.add_argument("--question-id", help="control question id for --dry-run")
    parser.add_argument("--top-k", type=int, default=settings.DEFAULT_TOP_K)
    parser.add_argument(
        "--context-size",
        type=int,
        choices=settings.ALLOWED_CONTEXT_SIZES,
        default=settings.DEFAULT_CONTEXT_SIZE,
    )
    parser.add_argument(
        "--max-output",
        type=int,
        default=settings.DEFAULT_MAX_OUTPUT_TOKENS,
    )
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument(
        "--control", type=Path, default=settings.TASK22_CONTROL_DATASET
    )
    parser.add_argument("--trap", type=Path, default=settings.TASK24_TRAP_DATASET)
    return parser


def _preflight(
    reader: Task21Reader,
    bundle: DatasetBundle,
    *,
    output: TextIO,
) -> int:
    report = reader.verify()
    print(f"[preflight] db: {report['db_path']}", file=output)
    print(f"[preflight] db_sha256: {report['db_sha256']}", file=output)
    if report["active"]:
        active = report["active"]
        print(
            f"[preflight] active: {active['family']} {active['index_id']}",
            file=output,
        )
        print(f"[preflight] fingerprint: {active['build_fingerprint']}", file=output)
        print(
            f"[preflight] chunks/documents: {active['chunk_count']}/{active['document_count']}",
            file=output,
        )
    print(
        f"[preflight] control: {len(bundle.control)} questions, sha256={bundle.control_sha256}",
        file=output,
    )
    print(
        f"[preflight] traps: {len(bundle.traps)} questions, sha256={bundle.trap_sha256}",
        file=output,
    )
    if not report["ok"]:
        for error in report["errors"]:
            print(f"[preflight] error: {error}", file=output)
        return 3
    return 0


def _pick_question(bundle: DatasetBundle, question_id: str | None) -> Question:
    if question_id is None:
        return bundle.control[0]
    for question in bundle.control:
        if question.id == question_id:
            return question
    raise KeyError(question_id)


def _dry_run(
    reader: Task21Reader,
    bundle: DatasetBundle,
    args: argparse.Namespace,
    *,
    output: TextIO,
) -> int:
    _, chunks = reader.read_chunks()
    question = _pick_question(bundle, args.question_id)
    retriever = LexicalRetriever(chunks)
    retrieved = retriever.retrieve(question, top_k=args.top_k)
    manager = ContextManager(
        context_size=args.context_size,
        max_output_tokens=args.max_output,
    )
    context = manager.select(question, retrieved, top_k=args.top_k)
    print(f"[dry-run] question: {question.id}", file=output)
    print(
        f"[dry-run] context_size={args.context_size} max_output={args.max_output} "
        f"top_k={args.top_k}",
        file=output,
    )
    print(
        f"[dry-run] prompt_tokens={context.prompt_tokens} "
        f"evidence_budget={context.budget.evidence_budget} "
        f"included={len(context.included)} dropped={len(context.dropped)} "
        f"truncated={context.truncated} overflow={context.context_overflow}",
        file=output,
    )
    for item in context.included:
        print(
            f"[context] {item.label} rank={item.rank} score={item.score:.3f} "
            f"{item.chunk.chunk_id} {item.chunk.source}:{item.chunk.line_start}-{item.chunk.line_end}",
            file=output,
        )
    for item in context.dropped:
        print(
            f"[dropped] rank={item.rank} {item.chunk.chunk_id} {item.chunk.source}",
            file=output,
        )
    print("[dry-run] no model was started", file=output)
    return 0


def run_cli(
    argv: list[str] | None = None,
    *,
    output: TextIO = sys.stdout,
    error_output: TextIO = sys.stderr,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.preflight and not args.dry_run:
        parser.print_help(output)
        return 0
    reader = Task21Reader(args.db)
    try:
        bundle = load_bundle(args.control, args.trap)
        code = 0
        if args.preflight:
            code = _preflight(reader, bundle, output=output)
        if code == 0 and args.dry_run:
            code = _dry_run(reader, bundle, args, output=output)
        return code
    except (Task21ReadError, ValueError, KeyError) as exc:
        print(f"[error] {exc}", file=error_output)
        return 3
    finally:
        reader.close()


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
