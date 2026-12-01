"""CLI аудита исходных файлов корпуса."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

from corpus_audit import STATUS_BLOCKED, STATUS_CLEAN, STATUS_REVIEW, audit_many, write_report  # noqa: E402
from corpus_sources import CORPUS_SOURCES  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Аудит корпуса Дня 21")
    parser.add_argument("--report", type=Path, default=PROJECT_ROOT / "results" / "corpus_audit.json")
    parser.add_argument("--strict", action="store_true", help="exit 2 при review/blocked")
    args = parser.parse_args(argv)

    items = audit_many(REPO_ROOT, CORPUS_SOURCES, PROJECT_ROOT / "corpus" / "audit_overrides.json")
    write_report(args.report, items)

    for item in items:
        print(
            f"{item['status']:16s} {item['origin']} "
            f"words={item['words']} chars={item['chars']} lines={item['nonblank_lines']}"
        )
        for finding in item["findings"][:5]:
            print(
                f"    {finding['severity']:14s} {finding['type']:20s} "
                f"line={finding['line']} {finding['masked_fragment']}"
            )
    summary = {
        STATUS_CLEAN: sum(1 for item in items if item["status"] == STATUS_CLEAN),
        STATUS_REVIEW: sum(1 for item in items if item["status"] == STATUS_REVIEW),
        STATUS_BLOCKED: sum(1 for item in items if item["status"] == STATUS_BLOCKED),
    }
    print(f"summary: {summary}")
    print(f"report: {args.report}")
    if args.strict and (summary[STATUS_REVIEW] or summary[STATUS_BLOCKED]):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
