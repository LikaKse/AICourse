"""Attach hash-bound manual semantic review and render a reviewed report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings
from experiment import load_results
from metrics import control_metrics, render_report, trap_metrics
from semantic_review import load_review
from scripts.audit_traps import load_traps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Finalize Day24 report")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--metrics-output", type=Path)
    args = parser.parse_args(argv)
    run_dir = args.run_dir
    config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
    results = load_results(run_dir)
    traps = load_traps(settings.TRAP_DATASET)
    review = load_review(args.review)
    control = control_metrics(results, semantic_review=review)
    traps_metrics = trap_metrics(results, traps)
    trap_audit = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
    calibration = json.loads(
        settings.CALIBRATION_RESULTS_PATH.read_text(encoding="utf-8")
    )
    report = render_report(
        config=config,
        control=control,
        traps=traps_metrics,
        results=results,
        trap_audit=trap_audit,
        calibration=calibration,
    )
    output = args.output or (run_dir / "report_reviewed.md")
    if output.exists():
        print(f"ERROR: {output} уже существует; перезапись запрещена", file=sys.stderr)
        return 2
    output.write_text(report + "\n", encoding="utf-8")
    reviewed_metrics = args.metrics_output or (
        run_dir / "metrics_control_reviewed.json"
    )
    if reviewed_metrics.exists():
        print(
            f"ERROR: {reviewed_metrics} уже существует; перезапись запрещена",
            file=sys.stderr,
        )
        return 2
    reviewed_metrics.write_text(
        json.dumps(control, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "report": str(output),
        "metrics": str(reviewed_metrics),
        "semantic_status": control["semantic"]["status"],
        "fully_supported_answer_rate": control["semantic"]["answer_level"][
            "fully_supported_answer_rate"
        ],
        "at_least_partially_supported_answer_rate": control["semantic"][
            "answer_level"
        ]["at_least_partially_supported_answer_rate"],
        "answer_review_coverage": control["semantic"]["answer_level"][
            "answer_review_coverage"
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
