#!/usr/bin/env python3
"""Render the Qwen2.5 ChatML prompt and count tokens with the pinned tokenizer.

The llama-cli build used in this manual check does not emit prompt/generated
token counts, only tokens/sec. This helper re-renders the exact ChatML prompt
from the GGUF chat template and re-tokenizes the visible answer text. The
answer count is a proxy, not a counter reported by llama-cli.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from day26_tokenizer import (  # noqa: E402
    TRUSTED_TOKENIZER_BINARY_SHA256,
    count_prompt_tokens,
    sha256_file,
)

ROOT = Path(__file__).resolve().parents[2]
TOKENIZER = ROOT / "llama-b13044" / "llama-tokenize"
MODEL = (
    ROOT
    / "quarantine"
    / "models"
    / "model_a"
    / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
)
HERE = Path(__file__).resolve().parent

SYSTEM = "You are Qwen, created by Alibaba Cloud. You are a helpful assistant."
TEMPLATE = (
    "<|im_start|>system\n"
    + SYSTEM
    + "<|im_end|>\n"
    + "<|im_start|>user\n"
    + "{prompt}"
    + "<|im_end|>\n"
    + "<|im_start|>assistant\n"
)


def count(path: Path) -> int:
    return count_prompt_tokens(
        tokenizer_binary=TOKENIZER,
        model_file=MODEL,
        prompt_file=path,
        trusted_binary_sha256=TRUSTED_TOKENIZER_BINARY_SHA256,
        expected_model_sha256=sha256_file(MODEL),
    )


def extract_answer(response_text: str, prompt_text: str) -> str:
    marker = "\n> " + prompt_text.strip() + "\n"
    if marker not in response_text:
        raise SystemExit("prompt echo marker not found")
    body = response_text.split(marker, 1)[1]
    body = body.split("\n\n[ Prompt:", 1)[0]
    return body.strip() + "\n"


def main() -> int:
    results = {}
    for index in (1, 2, 3):
        prompt_path = HERE / f"prompt_{index}.txt"
        response_path = HERE / f"run_{index}.response.txt"
        prompt_text = prompt_path.read_text(encoding="utf-8")
        # llama-cli receives the file content; test both with and without the
        # trailing newline so the difference is explicit.
        rendered_no_nl = TEMPLATE.format(prompt=prompt_text.rstrip("\n"))
        rendered_with_nl = TEMPLATE.format(prompt=prompt_text)
        no_nl_path = HERE / f"rendered_prompt_{index}_no_trailing_nl.txt"
        with_nl_path = HERE / f"rendered_prompt_{index}_with_trailing_nl.txt"
        no_nl_path.write_text(rendered_no_nl, encoding="utf-8")
        with_nl_path.write_text(rendered_with_nl, encoding="utf-8")

        answer = extract_answer(
            response_path.read_text(encoding="utf-8", errors="replace"),
            prompt_text,
        )
        answer_path = HERE / f"answer_{index}.txt"
        answer_path.write_text(answer, encoding="utf-8")

        results[index] = {
            "prompt_tokens_no_trailing_nl": count(no_nl_path),
            "prompt_tokens_with_trailing_nl": count(with_nl_path),
            "answer_proxy_tokens": count(answer_path),
            "rendered_prompt_sha256_no_nl": sha256_file(no_nl_path),
            "rendered_prompt_sha256_with_nl": sha256_file(with_nl_path),
            "answer_sha256": sha256_file(answer_path),
        }
    print(json.dumps(results, indent=2, ensure_ascii=False))
    (HERE / "token_counts.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
