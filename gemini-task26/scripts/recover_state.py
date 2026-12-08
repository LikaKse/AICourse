#!/usr/bin/env python3
"""Explicit recovery for stale (previous-boot) Day26 state markers.

This script never clears a marker for the current boot and never clears state
automatically.  It requires an explicit current boot id and confirmation that
no related processes remain.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from day26_state import (  # noqa: E402
    StateError,
    clear_stale_emergency_block,
    clear_stale_run_in_progress,
    read_emergency_block,
    read_run_in_progress,
)

STATE_DIR = ROOT / "results" / "state"


def main() -> int:
    parser = argparse.ArgumentParser(description="Recover stale Day26 state")
    parser.add_argument("--state-dir", default=str(STATE_DIR))
    parser.add_argument("--current-boot-id", required=True)
    parser.add_argument("--clear-stale-progress", action="store_true")
    parser.add_argument("--clear-stale-emergency", action="store_true")
    parser.add_argument("--confirm-no-processes", action="store_true")
    args = parser.parse_args()
    if not args.clear_stale_progress and not args.clear_stale_emergency:
        print("ERROR: choose an explicit recovery action", file=sys.stderr)
        return 2
    try:
        progress = read_run_in_progress(args.state_dir)
        emergency = read_emergency_block(args.state_dir)
    except StateError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 3
    if args.clear_stale_progress:
        if progress is None:
            print("no run_in_progress marker")
        else:
            try:
                clear_stale_run_in_progress(
                    args.state_dir,
                    current_boot_id=args.current_boot_id,
                    confirm_no_processes=args.confirm_no_processes,
                )
            except StateError as exc:
                print(f"REFUSED: {exc}", file=sys.stderr)
                return 3
            print("stale run_in_progress cleared")
    if args.clear_stale_emergency:
        if emergency is None:
            print("no emergency marker")
        else:
            try:
                clear_stale_emergency_block(
                    args.state_dir,
                    current_boot_id=args.current_boot_id,
                    confirm_no_processes=args.confirm_no_processes,
                )
            except StateError as exc:
                print(f"REFUSED: {exc}", file=sys.stderr)
                return 3
            print("stale emergency marker cleared")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
