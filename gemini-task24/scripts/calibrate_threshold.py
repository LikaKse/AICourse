"""Calibrate Day24 relevance gate on the dedicated 8+8 calibration set."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings
from relevance_gate import anchor_coverage
from retrieval import VectorRetriever
from scripts.audit_calibration import load_calibration
from task21_reader import Task21Reader, load_e5_embedder


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _confusion(
    rows: list[dict],
    cosine_threshold: float,
    anchor_threshold: float,
    min_chunks: int,
) -> dict:
    tp = tn = fp = fn = 0
    for row in rows:
        support_count = sum(
            1 for score in row["scores"] if score >= cosine_threshold
        )
        passed = (
            row["top1"] >= cosine_threshold
            and row["anchor_coverage"] >= anchor_threshold
            and support_count >= min_chunks
        )
        if row["label"] == "answerable":
            if passed:
                tp += 1
            else:
                fn += 1
        else:
            if passed:
                fp += 1
            else:
                tn += 1
    tpr = tp / (tp + fn) if tp + fn else 0.0
    tnr = tn / (tn + fp) if tn + fp else 0.0
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tpr
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "tpr": round(tpr, 6),
        "tnr": round(tnr, 6),
        "balanced_accuracy": round((tpr + tnr) / 2, 6),
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
    }


def calibrate(
    *,
    db_path: Path,
    calibration_path: Path,
    family: str = settings.DEFAULT_FAMILY,
    top_k: int = settings.TOP_K,
    raw_k: int = settings.RAW_K,
) -> tuple[dict, dict]:
    questions = load_calibration(calibration_path)
    reader = Task21Reader(db_path)
    try:
        embedder = load_e5_embedder(local_files_only=True)
        retriever = VectorRetriever(reader, embedder)
        rows: list[dict] = []
        for question in questions:
            evidence = retriever.retrieve(
                question.question, family, raw_k=raw_k, top_k=top_k
            )
            scores = [item.score for item in evidence]
            coverage, matched, total, debug = anchor_coverage(
                question.question, evidence
            )
            rows.append(
                {
                    "id": question.id,
                    "question": question.question,
                    "label": question.label,
                    "expected_behavior": question.expected_behavior,
                    "rationale": question.rationale,
                    "origin": question.origin,
                    "top1": scores[0] if scores else 0.0,
                    "top2": scores[1] if len(scores) > 1 else 0.0,
                    "mean_top_k": sum(scores) / len(scores) if scores else 0.0,
                    "anchor_coverage": coverage,
                    "anchors_total": total,
                    "anchors_matched": matched,
                    "anchor_debug": debug,
                    "scores": scores,
                }
            )
        active = reader.active(family)
        db_sha = reader.sha256()
    finally:
        reader.close()

    cosine_grid = [round(0.50 + index * 0.01, 2) for index in range(46)]
    anchor_grid = [round(index * 0.05, 2) for index in range(21)]
    candidates: list[dict] = []
    for cosine in cosine_grid:
        for anchor in anchor_grid:
            for min_chunks in (1, 2):
                metrics = _confusion(rows, cosine, anchor, min_chunks)
                candidates.append(
                    {
                        "cosine_threshold": cosine,
                        "anchor_threshold": anchor,
                        "min_supporting_chunks": min_chunks,
                        **metrics,
                    }
                )
    candidates.sort(
        key=lambda item: (
            -item["balanced_accuracy"],
            -item["cosine_threshold"],
            -item["anchor_threshold"],
            -item["min_supporting_chunks"],
        )
    )
    selected = dict(candidates[0])
    alternatives: list[dict] = []
    seen: set[tuple] = set()
    for candidate in candidates:
        key = (
            candidate["cosine_threshold"],
            candidate["anchor_threshold"],
            candidate["min_supporting_chunks"],
        )
        if key in seen:
            continue
        seen.add(key)
        alternatives.append(candidate)
        if len(alternatives) >= 11:
            break
    # Pareto frontier: no other candidate has both TPR and TNR at least as high.
    pareto: list[dict] = []
    for candidate in candidates:
        dominated = any(
            other["tpr"] >= candidate["tpr"]
            and other["tnr"] >= candidate["tnr"]
            and (
                other["tpr"] > candidate["tpr"]
                or other["tnr"] > candidate["tnr"]
            )
            for other in candidates
        )
        if not dominated:
            pareto.append(candidate)
    pareto.sort(
        key=lambda item: (
            -item["balanced_accuracy"],
            -item["cosine_threshold"],
            -item["anchor_threshold"],
        )
    )
    warning = (
        "Experimental calibration on 16 items (8 positive + 8 negative); "
        "this is not a statistical guarantee. Control and trap sets were not used."
    )
    selected_gate_rows: list[dict] = []
    for row in rows:
        # support_count is computed from scores under the selected threshold.
        support_count = sum(
            1 for score in row["scores"] if score >= selected["cosine_threshold"]
        )
        passed = (
            row["top1"] >= selected["cosine_threshold"]
            and row["anchor_coverage"] >= selected["anchor_threshold"]
            and support_count >= selected["min_supporting_chunks"]
        )
        expected_pass = row["expected_behavior"] == "gate_pass"
        selected_gate_rows.append(
            {
                **row,
                "support_count": support_count,
                "gate_passed": passed,
                "expected_gate_pass": expected_pass,
                "correct": passed == expected_pass,
                "result": (
                    "TP" if passed and expected_pass
                    else "FN" if not passed and expected_pass
                    else "FP" if passed and not expected_pass
                    else "TN"
                ),
            }
        )
    results = {
        "schema_version": settings.CALIBRATION_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db_path": str(db_path),
        "db_sha256": db_sha,
        "family": family,
        "index_id": active.index_id,
        "chunk_count": active.chunk_count,
        "document_count": active.document_count,
        "dataset_path": str(calibration_path),
        "dataset_sha256": _sha256_bytes(calibration_path.read_bytes()),
        "sample_size": {
            "positives": sum(1 for row in rows if row["label"] == "answerable"),
            "negatives": sum(1 for row in rows if row["label"] == "unanswerable"),
            "total": len(rows),
        },
        "grid": {
            "cosine": {"min": 0.50, "max": 0.95, "step": 0.01},
            "anchor": {"min": 0.0, "max": 1.0, "step": 0.05},
            "min_supporting_chunks": [1, 2],
        },
        "selected": selected,
        "alternatives": alternatives,
        "pareto_frontier": pareto[:20],
        "per_question": selected_gate_rows,
        "warning": warning,
        "note": "selected by balanced accuracy with conservative tie-break",
    }
    results_bytes = _json_bytes(results)
    results_sha = _sha256_bytes(results_bytes)
    threshold = {
        "schema_version": settings.THRESHOLD_SCHEMA_VERSION,
        "cosine_threshold": selected["cosine_threshold"],
        "anchor_threshold": selected["anchor_threshold"],
        "min_supporting_chunks": selected["min_supporting_chunks"],
        "calibration_dataset_sha256": results["dataset_sha256"],
        "calibration_results_sha256": results_sha,
        "sample_size": results["sample_size"]["total"],
        "method": "grid_balanced_accuracy_conservative_tiebreak",
        "warning": warning,
        "created_at": results["generated_at"],
    }
    return threshold, results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calibrate Day24 threshold")
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--calibration", type=Path, default=settings.CALIBRATION_DATASET)
    parser.add_argument("--out", type=Path, default=settings.THRESHOLD_PATH)
    parser.add_argument("--results", type=Path, default=settings.CALIBRATION_RESULTS_PATH)
    parser.add_argument("--family", default=settings.DEFAULT_FAMILY)
    parser.add_argument("--top-k", type=int, default=settings.TOP_K)
    parser.add_argument("--raw-k", type=int, default=settings.RAW_K)
    args = parser.parse_args(argv)
    threshold, results = calibrate(
        db_path=args.db,
        calibration_path=args.calibration,
        family=args.family,
        top_k=args.top_k,
        raw_k=args.raw_k,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.results.parent.mkdir(parents=True, exist_ok=True)
    args.results.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    args.out.write_text(
        json.dumps(threshold, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "threshold": threshold,
        "selected": results["selected"],
        "sample_size": results["sample_size"],
        "warning": results["warning"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
