"""Сборка корпуса Дня 21: аудит → копирование clean-файлов → manifest."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

from corpus_audit import (  # noqa: E402
    STATUS_BLOCKED,
    STATUS_CLEAN,
    STATUS_REVIEW,
    audit_file,
    audit_many,
    write_report,
)
from corpus_sources import CORPUS_SOURCES, SAFE_REPLACEMENTS  # noqa: E402

CORPUS_DIR = PROJECT_ROOT / "corpus"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
AUDIT_PATH = PROJECT_ROOT / "results" / "corpus_audit.json"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def title_for(text: str, origin: str, fmt: str) -> str:
    if fmt == "markdown":
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                return stripped[2:].strip()
            if stripped.lower().startswith("title:"):
                return stripped.split(":", 1)[1].strip().strip("\"'")
    if fmt == "python":
        try:
            module = ast.parse(text)
            doc = ast.get_docstring(module) or ""
            first = next((line.strip() for line in doc.splitlines() if line.strip()), "")
            if first:
                return first
        except SyntaxError:
            pass
    if fmt == "text":
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if first:
            return first[:100]
    return Path(origin).stem


def file_stats(text: str) -> tuple[int, int, int]:
    return len(text.split()), len(text), sum(1 for line in text.splitlines() if line.strip())


def build(force: bool) -> int:
    items = audit_many(REPO_ROOT, CORPUS_SOURCES, CORPUS_DIR / "audit_overrides.json")

    # Если report.md не прошёл аудит — заменяем его безопасным README.
    final_items: list[dict] = []
    used_origins = {item["origin"] for item in items}
    replacements = list(SAFE_REPLACEMENTS)
    for item in items:
        if item["status"] == STATUS_CLEAN:
            final_items.append(item)
            continue
        if item["origin"].endswith("results/personalization/report.md"):
            replacement = None
            while replacements:
                origin, corpus_path, fmt = replacements.pop(0)
                if origin in used_origins:
                    continue
                candidate = audit_file(REPO_ROOT, origin)
                if candidate.status == STATUS_CLEAN:
                    replacement = {
                        **candidate.to_dict(),
                        "origin": origin,
                        "corpus_path": corpus_path,
                        "format": fmt,
                        "replacement_for": item["origin"],
                    }
                    used_origins.add(origin)
                    break
            if replacement is None:
                print("ERROR: report.md не прошёл аудит, безопасная замена не найдена.")
                return 2
            final_items.append(replacement)
            continue
        print(
            f"ERROR: {item['origin']} имеет статус {item['status']}; "
            "копирование запрещено. Нужен ручной override с совпадающим SHA-256."
        )
        return 2

    write_report(AUDIT_PATH, final_items)

    if force:
        for name in ("docs", "code", "text", "pdf"):
            target = CORPUS_DIR / name
            if target.exists():
                shutil.rmtree(target)

    documents: list[dict] = []
    for item in final_items:
        if item["status"] != STATUS_CLEAN:
            print(f"ERROR: {item['origin']} не clean после аудита.")
            return 2
        origin = REPO_ROOT / item["origin"]
        destination = CORPUS_DIR / item["corpus_path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origin, destination)
        text = destination.read_text(encoding="utf-8")
        words, chars, lines = file_stats(text)
        payload = {
            "origin": item["origin"],
            "corpus_path": item["corpus_path"],
            "format": item["format"],
            "title": title_for(text, item["origin"], item["format"]),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "words": words,
            "chars": chars,
            "nonblank_lines": lines,
            "bytes": destination.stat().st_size,
        }
        if item.get("replacement_for"):
            payload["replacement_for"] = item["replacement_for"]
        documents.append(payload)

    code_lines = sum(doc["nonblank_lines"] for doc in documents if doc["format"] == "python")
    prose_words = sum(doc["words"] for doc in documents if doc["format"] != "python")
    total_words = sum(doc["words"] for doc in documents)
    total_chars = sum(doc["chars"] for doc in documents)
    total_lines = sum(doc["nonblank_lines"] for doc in documents)
    word_pages = total_words / 500
    code_pages = code_lines / 50
    format_aware_pages = prose_words / 500 + code_pages

    manifest = {
        "version": 1,
        "built_at": utc_now_iso(),
        "documents": documents,
        "totals": {
            "documents": len(documents),
            "words": total_words,
            "chars": total_chars,
            "nonblank_lines": total_lines,
            "code_nonblank_lines": code_lines,
            "prose_words": prose_words,
            "word_equivalent_pages": round(word_pages, 2),
            "code_equivalent_pages": round(code_pages, 2),
            "format_aware_pages": round(format_aware_pages, 2),
            "by_format": {
                fmt: sum(1 for doc in documents if doc["format"] == fmt)
                for fmt in sorted({doc["format"] for doc in documents})
            },
        },
    }
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"manifest: {MANIFEST_PATH}")
    print(json.dumps(manifest["totals"], ensure_ascii=False, indent=2))
    print(f"audit: {AUDIT_PATH}")
    if word_pages < 20:
        print(f"ERROR: word_equivalent_pages={word_pages:.2f} < 20")
        return 3
    return 0


def check() -> int:
    if not MANIFEST_PATH.is_file():
        print(f"ERROR: manifest не найден: {MANIFEST_PATH}")
        return 1
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    for doc in manifest.get("documents", []):
        path = CORPUS_DIR / doc["corpus_path"]
        if not path.is_file():
            print(f"ERROR: отсутствует {path}")
            return 1
        actual = hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
        if actual != doc["sha256"]:
            print(f"ERROR: SHA-256 не совпадает: {doc['corpus_path']}")
            return 1
    totals = manifest["totals"]
    print(json.dumps(totals, ensure_ascii=False, indent=2))
    if totals["word_equivalent_pages"] < 20:
        print("ERROR: объём меньше 20 word-страниц")
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сборка корпуса Дня 21")
    parser.add_argument("--force", action="store_true", help="перезаписать corpus/docs, code, text")
    parser.add_argument("--check", action="store_true", help="только проверить manifest")
    args = parser.parse_args(argv)
    return check() if args.check else build(args.force)


if __name__ == "__main__":
    raise SystemExit(main())
