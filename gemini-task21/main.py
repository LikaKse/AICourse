"""CLI Дня 21: аудит корпуса, индексация, сравнение, проверка, поиск."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import config
from corpus import load_manifest
from corpus_audit import audit_many, write_report
from corpus_sources import CORPUS_SOURCES
from embeddings import E5Embedder
from pipeline import build_all, build_index
from search import search
from statistics import write_comparison, write_index_manifest
from storage import IndexStore

logger = logging.getLogger("task21")


def setup_logging(verbose: bool) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s", "%H:%M:%S")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(fmt)
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    logging.getLogger("task21").setLevel(logging.DEBUG if verbose else logging.INFO)


def open_store(path: Path) -> IndexStore:
    return IndexStore(path)


def cmd_audit_corpus(args) -> int:
    items = audit_many(config.REPO_ROOT, CORPUS_SOURCES, config.AUDIT_OVERRIDES)
    write_report(config.RESULTS_DIR / "corpus_audit.json", items)
    for item in items:
        print(f"{item['status']:16s} {item['origin']} words={item['words']} chars={item['chars']} lines={item['nonblank_lines']}")
    counts = {
        "clean": sum(1 for item in items if item["status"] == "clean"),
        "review_required": sum(1 for item in items if item["status"] == "review_required"),
        "blocked": sum(1 for item in items if item["status"] == "blocked"),
    }
    print(json.dumps(counts, ensure_ascii=False))
    return 0 if counts["review_required"] == 0 and counts["blocked"] == 0 else 2


def cmd_corpus_info(args) -> int:
    manifest = load_manifest()
    print(json.dumps(manifest["totals"], ensure_ascii=False, indent=2))
    for doc in manifest["documents"]:
        print(f"{doc['format']:8s} {doc['words']:5d}w {doc['chars']:6d}c {doc['nonblank_lines']:4d}l  {doc['origin']}")
    return 0


def _load_embedder(args) -> E5Embedder:
    return E5Embedder(
        model_name=args.model or config.MODEL_NAME,
        revision=args.revision or config.MODEL_REVISION,
        local_files_only=args.offline,
        batch_size=args.batch_size,
    )


def cmd_index(args) -> int:
    store = open_store(Path(args.db) if args.db else config.DEFAULT_DB)
    embedder = _load_embedder(args)
    try:
        families = ("fixed", "structural") if args.index == "all" else (args.index,)
        for family in families:
            result = build_index(
                family,
                store,
                embedder,
                rebuild=args.rebuild,
                limit=args.limit,
            )
            print(
                f"{family}: index_id={result.index_id} chunks={result.chunks} "
                f"documents={result.documents} skipped={result.skipped} "
                f"fingerprint={result.build_fingerprint[:16]}"
            )
        write_index_manifest(store, config.RESULTS_DIR)
    finally:
        store.close()
    return 0


def cmd_compare(args) -> int:
    store = open_store(Path(args.db) if args.db else config.DEFAULT_DB)
    try:
        data = write_comparison(store, config.RESULTS_DIR)
        write_index_manifest(store, config.RESULTS_DIR)
        print(json.dumps({
            "fixed": data["indexes"]["fixed"]["chunks"],
            "structural": data["indexes"]["structural"]["chunks"],
            "better_context": data["comparison"]["better_context"],
        }, ensure_ascii=False, indent=2))
        print(f"comparison: {config.RESULTS_DIR / 'comparison.json'}")
        print(f"report: {config.RESULTS_DIR / 'comparison.md'}")
    finally:
        store.close()
    return 0


def cmd_verify(args) -> int:
    store = open_store(Path(args.db) if args.db else config.DEFAULT_DB)
    try:
        result = store.verify_all()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        ok = all(
            isinstance(value, dict) and value.get("ok", False)
            for key, value in result.items()
            if key in {"fixed", "structural"}
        )
        return 0 if ok else 1
    finally:
        store.close()


def cmd_search(args) -> int:
    store = open_store(Path(args.db) if args.db else config.DEFAULT_DB)
    embedder = _load_embedder(args)
    try:
        families = ("fixed", "structural") if args.family == "both" else (args.family,)
        for family in families:
            results = search(store, family, args.search, embedder, top_k=args.top_k)
            print(f"=== {family} ===")
            for item in results:
                print(
                    f"{item['score']:.6f} {item['source']}:{item['line_start']}-{item['line_end']} "
                    f"[{item['section']}] {item['text'][:120]!r}"
                )
    finally:
        store.close()
    return 0


def cmd_prune(args) -> int:
    store = open_store(Path(args.db) if args.db else config.DEFAULT_DB)
    try:
        if args.prune_documents:
            print(f"removed documents={store.prune_documents()}")
        else:
            print(f"removed builds={store.prune(args.prune)}")
    finally:
        store.close()
    return 0


def cmd_demo(args) -> int:
    print("=== corpus ===")
    cmd_corpus_info(args)
    print("=== audit ===")
    audit_code = cmd_audit_corpus(args)
    if audit_code != 0:
        print("Аудит требует ручной проверки; индексация остановлена.")
        return audit_code
    print("=== index ===")
    store = open_store(Path(args.db) if args.db else config.DEFAULT_DB)
    embedder = _load_embedder(args)
    try:
        results = build_all(store, embedder, rebuild=args.rebuild)
        for result in results:
            print(f"{result.family}: {result.index_id} chunks={result.chunks} skipped={result.skipped}")
        write_index_manifest(store, config.RESULTS_DIR)
    finally:
        store.close()
    print("=== verify ===")
    verify_code = cmd_verify(args)
    print("=== compare ===")
    cmd_compare(args)
    print("=== search ===")
    args.family = "both"
    args.search = "Как устроена долговременная память?"
    cmd_search(args)
    return verify_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="День 21: индексация документов")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit-corpus", action="store_true", help="аудит исходных файлов")
    mode.add_argument("--corpus-info", action="store_true", help="состав и объём корпуса")
    mode.add_argument("--index", choices=("fixed", "structural", "all"), help="построить индекс")
    mode.add_argument("--compare", action="store_true", help="сравнить активные индексы")
    mode.add_argument("--verify", action="store_true", help="проверить метаданные и целостность")
    mode.add_argument("--search", help="поиск по активному индексу")
    mode.add_argument("--prune", choices=("fixed", "structural", "all"), help="удалить retired-сборки")
    mode.add_argument("--prune-documents", action="store_true", help="удалить неиспользуемые документы")
    mode.add_argument("--demo", action="store_true", help="полный демонстрационный прогон")

    parser.add_argument("--db", type=Path, help="путь к SQLite")
    parser.add_argument("--model", help="имя модели")
    parser.add_argument("--revision", help="revision модели")
    parser.add_argument("--batch-size", type=int, default=config.BATCH_SIZE)
    parser.add_argument("--offline", action="store_true", help="не обращаться к Hugging Face")
    parser.add_argument("--rebuild", action="store_true", help="создать новую сборку")
    parser.add_argument("--limit", type=int, help="ограничить число документов")
    parser.add_argument("--family", choices=("fixed", "structural", "both"), default="both")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    if args.audit_corpus:
        return cmd_audit_corpus(args)
    if args.corpus_info:
        return cmd_corpus_info(args)
    if args.index:
        return cmd_index(args)
    if args.compare:
        return cmd_compare(args)
    if args.verify:
        return cmd_verify(args)
    if args.search:
        return cmd_search(args)
    if args.prune:
        return cmd_prune(args)
    if args.prune_documents:
        return cmd_prune(args)
    if args.demo:
        return cmd_demo(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
