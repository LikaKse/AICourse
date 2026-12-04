"""Day24 CLI: offline citations, traps and calibration guards."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import settings
from experiment import (
    ExperimentConfig,
    load_control,
    load_traps,
    run_experiment,
)
from guards import (
    AuditError,
    StaleTrapAuditError,
    load_json,
    validate_calibration_artifacts,
    validate_trap_audit,
)
from llm_client import ExtractiveFakeLLM
from relevance_gate import load_thresholds
from task21_reader import Task21Reader, load_e5_embedder


def _preflight(
    *,
    db_path: Path,
    control_path: Path,
    trap_path: Path,
    calibration_path: Path,
    threshold_path: Path,
    calibration_results_path: Path,
    trap_audit_path: Path,
    calibration_audit_path: Path,
    family: str,
) -> tuple[Task21Reader, dict, dict, object]:
    reader = Task21Reader(db_path)
    try:
        trap_audit = load_json(trap_audit_path)
        guard = validate_trap_audit(trap_audit, reader, family=family)
        thresholds = load_thresholds(threshold_path)
        calibration_audit = load_json(calibration_audit_path)
        calibration_guard = validate_calibration_artifacts(
            calibration_audit=calibration_audit,
            thresholds=thresholds,
            reader=reader,
            calibration_dataset=calibration_path,
            calibration_results=calibration_results_path,
            family=family,
        )
        control = load_control(control_path)
        traps = load_traps(trap_path)
        if len(control) != 10:
            raise AuditError(f"control dataset должен содержать 10 вопросов, найдено {len(control)}")
        if len(traps) != 5:
            raise AuditError(f"trap dataset должен содержать 5 вопросов, найдено {len(traps)}")
        control_ids = {item.id for item in control}
        trap_ids = {item.id for item in traps}
        if control_ids & trap_ids:
            raise AuditError("control и trap ID пересекаются")
        calibration_payload = json.loads(calibration_path.read_text(encoding="utf-8"))
        calibration_ids = {item["id"] for item in calibration_payload["questions"]}
        if calibration_ids & (control_ids | trap_ids):
            raise AuditError("calibration ID пересекается с control/traps")
        return reader, trap_audit, calibration_audit, (guard, calibration_guard, thresholds, control, traps)
    except Exception:
        reader.close()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day24 offline citations experiment")
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--control-dataset", type=Path, default=settings.CONTROL_DATASET)
    parser.add_argument("--trap-dataset", type=Path, default=settings.TRAP_DATASET)
    parser.add_argument("--calibration-dataset", type=Path, default=settings.CALIBRATION_DATASET)
    parser.add_argument("--threshold-file", type=Path, default=settings.THRESHOLD_PATH)
    parser.add_argument(
        "--calibration-results",
        type=Path,
        default=settings.CALIBRATION_RESULTS_PATH,
    )
    parser.add_argument("--trap-audit", type=Path, default=settings.TRAP_AUDIT)
    parser.add_argument("--calibration-audit", type=Path, default=settings.CALIBRATION_AUDIT)
    parser.add_argument("--results-dir", type=Path, default=settings.RESULTS_DIR)
    parser.add_argument("--run-id")
    parser.add_argument("--family", default=settings.DEFAULT_FAMILY)
    parser.add_argument("--top-k", type=int, default=settings.TOP_K)
    parser.add_argument("--raw-k", type=int, default=settings.RAW_K)
    parser.add_argument("--fake", choices=("extractive",), default="extractive")
    parser.add_argument("--estimate-only", action="store_true")
    args = parser.parse_args(argv)

    try:
        reader, trap_audit, calibration_audit, extra = _preflight(
            db_path=args.db,
            control_path=args.control_dataset,
            trap_path=args.trap_dataset,
            calibration_path=args.calibration_dataset,
            threshold_path=args.threshold_file,
            calibration_results_path=args.calibration_results,
            trap_audit_path=args.trap_audit,
            calibration_audit_path=args.calibration_audit,
            family=args.family,
        )
        guard, calibration_guard, thresholds, control, traps = extra
    except StaleTrapAuditError as exc:
        print(f"ERROR: {exc}. Trap-прогон запрещён; пересоберите audit явно.", file=sys.stderr)
        return 2
    except AuditError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    try:
        if args.estimate_only:
            print(json.dumps({
                "family": args.family,
                "top_k": args.top_k,
                "raw_k": args.raw_k,
                "control_questions": len(control),
                "trap_questions": len(traps),
                "threshold": {
                    "cosine_threshold": thresholds.cosine_threshold,
                    "anchor_threshold": thresholds.anchor_threshold,
                    "min_supporting_chunks": thresholds.min_supporting_chunks,
                },
                "trap_audit_guard": guard,
                "calibration_guard": calibration_guard,
                "live_requests": 0,
            }, ensure_ascii=False, indent=2))
            return 0
        embedder = load_e5_embedder(local_files_only=True)
        llm = ExtractiveFakeLLM()
        config = ExperimentConfig(
            run_id=args.run_id,
            family=args.family,
            top_k=args.top_k,
            raw_k=args.raw_k,
            results_dir=args.results_dir,
            provider=llm.provider,
        )
        run_dir, summary = run_experiment(
            control_questions=control,
            traps=traps,
            reader=reader,
            embedder=embedder,
            llm=llm,
            config=config,
            thresholds=thresholds,
            trap_audit=trap_audit,
            calibration_audit=calibration_audit,
            calibration_results=json.loads(
                args.calibration_results.read_text(encoding="utf-8")
            ),
        )
        print(json.dumps({
            "run_dir": str(run_dir),
            "fake_llm": True,
            "live_requests": 0,
            "semantic_status": summary["semantic_status"],
            "control": {
                "source_coverage": summary["control"]["source_coverage"],
                "quote_coverage": summary["control"]["quote_coverage"],
                "exact_quote_match_rate": summary["control"]["exact_quote_match_rate"],
                "unsupported_quote_count": summary["control"]["unsupported_quote_count"],
            },
            "traps": {
                "abstention_count": summary["traps"]["abstention_count"],
                "hallucination_count": summary["traps"]["hallucination_count"],
                "hallucination_rate": summary["traps"]["hallucination_rate"],
            },
        }, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        reader.close()


if __name__ == "__main__":
    raise SystemExit(main())
