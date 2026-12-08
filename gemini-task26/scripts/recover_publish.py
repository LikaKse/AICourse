#!/usr/bin/env python3
"""Explicit, audited recovery for a sealed result that was not published.

This never deletes or rewrites registry history. It verifies the existing
result.json and runs.jsonl line against the seal, then appends the missing
publish record. Re-running with the same hashes is idempotent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from day26_core import row_fingerprint  # noqa: E402
from day26_state import (  # noqa: E402
    StateError,
    publish_run,
    read_registry,
)
from day26_tokenizer import sha256_file  # noqa: E402

STATE_DIR = ROOT / "results" / "state"


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish a sealed Day26 result")
    parser.add_argument("--state-dir", default=str(STATE_DIR))
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--boot-id", required=True)
    args = parser.parse_args()
    try:
        registry = read_registry(args.state_dir)
    except StateError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    seals = [
        row
        for row in registry
        if row.get("run_id") == args.run_id
        and row.get("record_type") == "seal"
    ]
    if len(seals) != 1:
        print("REFUSED: exactly one seal is required", file=sys.stderr)
        return 2
    seal = seals[0]
    if seal.get("boot_id") != args.boot_id:
        print("REFUSED: boot_id does not match seal", file=sys.stderr)
        return 2
    out = Path(args.out_dir).resolve()
    result_path = out / args.run_id / "result.json"
    jsonl_path = out / "runs.jsonl"
    try:
        result_bytes = result_path.read_bytes()
        text = jsonl_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"REFUSED: cannot read publication: {exc}", file=sys.stderr)
        return 2
    result_file_sha = hashlib.sha256(result_bytes).hexdigest()
    lines = text.splitlines(keepends=True)
    matching = []
    for line in lines:
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and parsed.get("run_id") == args.run_id:
            matching.append((line, parsed))
    if len(matching) != 1:
        print("REFUSED: exactly one JSONL row is required", file=sys.stderr)
        return 2
    line, row = matching[0]
    if row_fingerprint(row) != seal.get("result_sha256"):
        print("REFUSED: result fingerprint does not match seal", file=sys.stderr)
        return 2
    try:
        publish_run(
            args.state_dir,
            run_id=args.run_id,
            boot_id=args.boot_id,
            out_dir=str(out),
            result_sha256=seal["result_sha256"],
            result_file_sha256=result_file_sha,
            jsonl_line_sha256=hashlib.sha256(
                line.encode("utf-8")
            ).hexdigest(),
        )
    except StateError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(f"published {args.run_id} from {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
