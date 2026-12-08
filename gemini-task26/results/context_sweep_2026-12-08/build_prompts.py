#!/usr/bin/env python3
"""Build real long-context prompts from project documentation.

Each prompt is a prefix of the same real project dossier plus the same
question. The tokenizer is the verified native llama-tokenize binary. No
synthetic filler tokens are used.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
TOKENIZER = ROOT / "runtime" / "llama-b13044-bin-macos-x64" / "llama-tokenize"
MODEL = (
    ROOT
    / "quarantine"
    / "models"
    / "model_a"
    / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
)
OUT = HERE / "prompts"
CONTEXTS = (2048, 4096, 8192, 16384)
GENERATION_TOKENS = 128
CONTEXT_MARGIN = 128

HEADER = (
    "You are reviewing the following local AI project documentation. "
    "Read the material carefully and answer the question at the end.\n\n"
)
QUESTION = (
    "\n\nQuestion: Based on the project documentation above, summarize the "
    "main safety, verification, and memory constraints, and list the "
    "unresolved risks. Answer concisely in at most 128 tokens.\n"
)

SOURCES = [
    ROOT / "README.md",
    ROOT / "RUNTIME_VERIFICATION.md",
    ROOT / "results" / "manual_qwen2.5-1.5b_2026-12-08" / "report.md",
    ROOT / "results" / "manual_qwen2.5-7b_2026-12-08" / "report.md",
    ROOT / "day26_tokenizer.py",
]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def count_tokens(text: str, tmp: Path) -> int:
    tmp.write_text(text, encoding="utf-8")
    proc = subprocess.run(
        [str(TOKENIZER), "-m", str(MODEL), "-f", str(tmp), "--ids"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(
            f"tokenizer failed ({proc.returncode}): {proc.stderr[-500:]}"
        )
    try:
        ids = json.loads(proc.stdout.strip())
    except json.JSONDecodeError as exc:
        raise SystemExit(f"tokenizer output is not a JSON list: {exc}") from exc
    if not isinstance(ids, list) or not ids:
        raise SystemExit("tokenizer returned an empty/non-list result")
    return len(ids)


def build_dossier() -> tuple[str, list[str]]:
    parts = []
    for source in SOURCES:
        parts.append(f"\n\n===== FILE: {source.name} =====\n\n")
        parts.append(source.read_text(encoding="utf-8", errors="replace"))
    text = "".join(parts)
    # Split into paragraph-sized chunks while preserving order. Blank lines
    # separate paragraphs in the Markdown/report sources; code blocks remain
    # attached to their surrounding paragraph.
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return text, paragraphs


def make_prompt(paragraphs: list[str], max_tokens: int, tmp: Path) -> tuple[str, int, int]:
    if not paragraphs:
        raise SystemExit("no source paragraphs")
    # Binary search the largest paragraph prefix that fits.
    lo, hi = 0, len(paragraphs)
    best_text = None
    best_count = None
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = HEADER + "\n\n".join(paragraphs[:mid]) + QUESTION
        count = count_tokens(candidate, tmp)
        if count <= max_tokens:
            best_text, best_count = candidate, count
            lo = mid
        else:
            hi = mid - 1
    if best_text is None:
        # Even the first paragraph is too large; use a character prefix.
        first = paragraphs[0]
        cut = max_tokens * 2
        candidate = HEADER + first[:cut] + QUESTION
        best_text = candidate
        best_count = count_tokens(candidate, tmp)
    return best_text, best_count, len(paragraphs)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / ".count.tmp"
    _, paragraphs = build_dossier()
    summary = {}
    for context in CONTEXTS:
        max_tokens = context - GENERATION_TOKENS - CONTEXT_MARGIN
        text, count, total_paras = make_prompt(paragraphs, max_tokens, tmp)
        path = OUT / f"prompt_{context}.txt"
        path.write_text(text, encoding="utf-8")
        summary[context] = {
            "file": str(path.relative_to(ROOT)),
            "tokens": count,
            "context_size": context,
            "generation_tokens": GENERATION_TOKENS,
            "reserve_tokens": context - count,
            "fits_with_generation": count + GENERATION_TOKENS <= context,
            "sha256": sha256_text(text),
            "source_paragraphs": total_paras,
        }
        print(context, count, path)
    tmp.unlink(missing_ok=True)
    (HERE / "prompt_counts.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
