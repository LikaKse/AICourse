"""План context sweep с фактическим tokenizer-based подсчётом.

Скрипт не запускает модель. Ручной ``--prompt-tokens`` как доказательство
длины prompt не принимается: токены считает tokenizer, привязанный к модели
и revision. Без tokenizer план не создаётся.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS))

from day26_core import check_context  # noqa: E402
from day26_tokenizer import (  # noqa: E402
    TRUSTED_TOKENIZER_BINARY_SHA256,
    TokenizerError,
    count_prompt_tokens,
    sha256_file,
    verify_manifest,
)
from run_experiment import (  # noqa: E402
    CONFIG_PATH,
    CONTEXT_SEQUENCE,
    PreflightError,
    find_model,
    load_config,
    verify_model_files,
)


def validate_context_sequence(contexts: list[int]) -> str | None:
    """Разрешён только непрерывный префикс 512 → 1024 → 2048 → 4096 → 8192."""
    if not contexts:
        return "contexts_empty"
    if contexts != list(CONTEXT_SEQUENCE[: len(contexts)]):
        return "context_sequence_must_be_contiguous_from_512"
    return None


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def _nonnegative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be non-negative")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description="Day26 context sweep planner")
    parser.add_argument("--contexts", default="512,1024,2048,4096,8192")
    parser.add_argument("--role", choices=("A", "B"), required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--tokenizer", required=True)
    parser.add_argument("--tokenizer-manifest", required=True)
    parser.add_argument("--output-tokens", type=_positive_int, default=128)
    parser.add_argument("--reserve-tokens", type=_nonnegative_int, default=64)
    parser.add_argument("--out")
    args = parser.parse_args()

    try:
        contexts = [int(item) for item in args.contexts.split(",") if item.strip()]
    except ValueError:
        print("ERROR: contexts must be comma-separated integers", file=sys.stderr)
        return 2
    if any(context <= 0 for context in contexts):
        print("ERROR: contexts must be positive integers", file=sys.stderr)
        return 2
    sequence_error = validate_context_sequence(contexts)
    if sequence_error:
        print(f"ERROR: {sequence_error}", file=sys.stderr)
        return 2
    prompt_path = Path(args.prompt)
    if not prompt_path.is_file():
        print(f"ERROR: prompt not found: {prompt_path}", file=sys.stderr)
        return 2
    try:
        config = load_config(CONFIG_PATH)
        model = find_model(config, args.role)
        files = verify_model_files(model, args.model_dir)
        manifest = verify_manifest(
            args.tokenizer_manifest,
            model_cfg=model,
            model_file_hashes=files.hashes,
            tokenizer_binary=args.tokenizer,
        )
        prompt_tokens = count_prompt_tokens(
            tokenizer_binary=args.tokenizer,
            model_file=files.primary_path,
            prompt_file=prompt_path,
            trusted_binary_sha256=TRUSTED_TOKENIZER_BINARY_SHA256,
            expected_model_sha256=files.hashes[0],
        )
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (TokenizerError, PreflightError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 4

    prompt_sha256 = sha256_file(prompt_path)
    manifest_sha256 = sha256_file(args.tokenizer_manifest)
    tokenizer_binary_sha256 = manifest.get("tokenizer_binary_sha256")
    model_file_sha256 = list(files.hashes)
    rows = []
    for context_size in contexts:
        check = check_context(
            prompt_tokens_actual=prompt_tokens,
            output_tokens_target=args.output_tokens,
            reserve_tokens=args.reserve_tokens,
            context_size=context_size,
        )
        rows.append(
            {
                "prompt_id": "context_sweep",
                "prompt_sha256": prompt_sha256,
                "context_size": context_size,
                "prompt_tokens_actual": prompt_tokens,
                "output_tokens_target": args.output_tokens,
                "reserve_tokens": args.reserve_tokens,
                "token_count_verified": True,
                "tokenizer_name": manifest.get("tokenizer_name"),
                "tokenizer_version": manifest.get("tokenizer_version"),
                "tokenizer_binary_sha256": tokenizer_binary_sha256,
                "tokenizer_manifest_sha256": manifest_sha256,
                "model_id": model.get("model_id"),
                "model_revision": model.get("revision"),
                "model_file_sha256": model_file_sha256,
                **check,
            }
        )
    payload = {
        "schema_version": "day26-context-plan-v3",
        "token_count_verified": True,
        "prompt_sha256": prompt_sha256,
        "prompt_tokens_actual": prompt_tokens,
        "model_id": model.get("model_id"),
        "model_revision": model.get("revision"),
        "model_file_sha256": model_file_sha256,
        "tokenizer_name": manifest.get("tokenizer_name"),
        "tokenizer_version": manifest.get("tokenizer_version"),
        "tokenizer_binary_sha256": tokenizer_binary_sha256,
        "tokenizer_manifest_sha256": manifest_sha256,
        "rows": rows,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        path = Path(args.out)
        if path.exists():
            print(f"ERROR: output exists: {path}", file=sys.stderr)
            return 3
        path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if all(row["fits"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
