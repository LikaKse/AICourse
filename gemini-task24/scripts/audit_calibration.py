"""Verify calibration dataset provenance and absence/support evidence."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings
from models import CalibrationQuestion
from task21_reader import Task21Reader


def load_calibration(path: str | Path = settings.CALIBRATION_DATASET) -> list[CalibrationQuestion]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    result: list[CalibrationQuestion] = []
    for item in payload["questions"]:
        result.append(
            CalibrationQuestion(
                id=item["id"],
                question=item["question"],
                label=item["label"],
                expected_behavior=item["expected_behavior"],
                rationale=item["rationale"],
                origin=item["origin"],
                supporting_chunk_ids=tuple(item.get("supporting_chunk_ids", [])),
                supporting_anchors=tuple(item.get("supporting_anchors", [])),
                absence_patterns=tuple(item.get("absence_patterns", [])),
                absence_evidence=item.get("absence_evidence", ""),
                similar_evidence=item.get("similar_evidence", ""),
            )
        )
    return result


def _matches(pattern: str, rows: list[dict]) -> list[dict]:
    try:
        compiled = re.compile(pattern.casefold())
    except re.error as exc:
        return [{"error": f"invalid regex {pattern!r}: {exc}"}]
    hits: list[dict] = []
    for row in rows:
        text = row["text"].casefold()
        for match in compiled.finditer(text):
            hits.append(
                {
                    "chunk_id": row["chunk_id"],
                    "source": row["source"],
                    "section": row["section"],
                    "pattern": pattern,
                    "snippet": text[max(0, match.start() - 60): match.end() + 100],
                }
            )
    return hits


def audit_calibration(
    reader: Task21Reader,
    questions: list[CalibrationQuestion],
    *,
    family: str = settings.DEFAULT_FAMILY,
    dataset_path: Path | None = None,
) -> dict:
    active, chunks, _vectors = reader.load_family(family)
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    rows = [
        {
            "chunk_id": chunk.chunk_id,
            "source": chunk.source,
            "section": chunk.section,
            "text": chunk.text,
        }
        for chunk in chunks
    ]
    coverage = reader.document_coverage(active.index_id)
    items: list[dict] = []
    for question in questions:
        item: dict = {
            "id": question.id,
            "question": question.question,
            "label": question.label,
            "expected_behavior": question.expected_behavior,
            "rationale": question.rationale,
            "origin": question.origin,
            "supporting_chunk_ids": list(question.supporting_chunk_ids),
            "supporting_anchors": list(question.supporting_anchors),
            "absence_patterns": list(question.absence_patterns),
            "missing_chunk_ids": [],
            "missing_anchors": [],
            "answer_matches": [],
            "support_ok": True,
            "absence_ok": True,
        }
        if question.label == "answerable":
            for chunk_id in question.supporting_chunk_ids:
                chunk = by_id.get(chunk_id)
                if chunk is None:
                    item["missing_chunk_ids"].append(chunk_id)
                    continue
                normalized = " ".join(chunk.text.casefold().split())
                for anchor in question.supporting_anchors:
                    if " ".join(anchor.casefold().split()) not in normalized:
                        item["missing_anchors"].append(
                            {"chunk_id": chunk_id, "anchor": anchor}
                        )
            item["support_ok"] = not item["missing_chunk_ids"] and not item["missing_anchors"]
            if not item["support_ok"]:
                item["absence_ok"] = False
            item["status"] = "valid" if item["support_ok"] else "invalid"
        elif question.label == "unanswerable":
            matches: list[dict] = []
            for pattern in question.absence_patterns:
                matches.extend(_matches(pattern, rows))
            item["answer_matches"] = matches
            item["absence_ok"] = not matches
            item["status"] = "valid" if item["absence_ok"] else "invalid"
        else:
            item["status"] = "invalid"
            item["support_ok"] = False
            item["absence_ok"] = False
        if question.label == "answerable" and question.expected_behavior != "gate_pass":
            item["status"] = "invalid"
        if question.label == "unanswerable" and question.expected_behavior != "gate_fail":
            item["status"] = "invalid"
        items.append(item)
    return {
        "schema_version": settings.CALIBRATION_AUDIT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db_path": str(reader.db_path),
        "db_sha256": reader.sha256(),
        "family": family,
        "index_id": active.index_id,
        "chunk_count": len(chunks),
        "document_count": len(coverage),
        "dataset_sha256": __import__("hashlib").sha256(
            Path(dataset_path or settings.CALIBRATION_DATASET).read_bytes()
        ).hexdigest(),
        "items": items,
        "all_valid": all(item["status"] == "valid" for item in items),
        "counts": {
            "answerable": sum(1 for item in questions if item.label == "answerable"),
            "unanswerable": sum(1 for item in questions if item.label == "unanswerable"),
            "total": len(questions),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Day24 calibration questions")
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--calibration", type=Path, default=settings.CALIBRATION_DATASET)
    parser.add_argument("--out", type=Path, default=settings.CALIBRATION_AUDIT)
    parser.add_argument("--family", default=settings.DEFAULT_FAMILY)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.out.exists() and not args.force:
        print("ERROR: calibration audit already exists; use --force", file=sys.stderr)
        return 2
    reader = Task21Reader(args.db)
    try:
        audit = audit_calibration(
            reader,
            load_calibration(args.calibration),
            family=args.family,
            dataset_path=args.calibration,
        )
    finally:
        reader.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "out": str(args.out),
        "all_valid": audit["all_valid"],
        "counts": audit["counts"],
        "chunk_count": audit["chunk_count"],
        "document_count": audit["document_count"],
    }, ensure_ascii=False, indent=2))
    return 0 if audit["all_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
