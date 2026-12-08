#!/usr/bin/env python3
"""Explicitly initialize fail-closed Day26 state before the first run.

The runner refuses to run when this marker/history is missing.  This is a
manual, offline operation; it does not download or execute anything.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from day26_state import StateError, init_state  # noqa: E402

STATE_DIR = ROOT / "results" / "state"


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize Day26 state")
    parser.add_argument("--state-dir", default=str(STATE_DIR))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    try:
        payload = init_state(args.state_dir, force=args.force)
    except StateError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(f"initialized {args.state_dir}: {payload['state_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
