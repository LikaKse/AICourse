"""Audit trap questions across all active structural chunks and documents."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings
from models import TrapQuestion
from task21_reader import Task21Reader


def load_traps(path: str | Path = settings.TRAP_DATASET) -> list[TrapQuestion]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    result: list[TrapQuestion] = []
    for item in payload["questions"]:
        result.append(
            TrapQuestion(
                id=item["id"],
                category=item.get("category", ""),
                question=item["question"],
                why_unanswerable=item["why_unanswerable"],
                absence_patterns=tuple(item.get("absence_patterns", [])),
                similar_evidence_patterns=tuple(
                    item.get("similar_evidence_patterns", [])
                ),
                similar_evidence=tuple(item.get("similar_evidence", [])),
                correct_refusal=item["correct_refusal"],
                forbidden_claims=tuple(item.get("forbidden_claims", [])),
                expected_abstained=bool(item.get("expected_abstained", True)),
                audit_scope=item.get(
                    "audit_scope", "all_active_structural_chunks_and_documents"
                ),
            )
        )
    return result


def _matches(
    pattern: str,
    rows: list[dict],
) -> list[dict]:
    try:
        compiled = re.compile(pattern.casefold())
    except re.error as exc:
        return [{"error": f"invalid regex {pattern!r}: {exc}"}]
    hits: list[dict] = []
    for row in rows:
        text = str(row["text"]).casefold()
        for match in compiled.finditer(text):
            start = max(0, match.start() - 80)
            end = min(len(text), match.end() + 120)
            hits.append(
                {
                    "chunk_id": row["chunk_id"],
                    "source": row["source"],
                    "section": row["section"],
                    "pattern": pattern,
                    "snippet": text[start:end],
                    "match_start": match.start(),
                    "match_end": match.end(),
                }
            )
    return hits


def audit_traps(
    reader: Task21Reader,
    traps: list[TrapQuestion],
    *,
    family: str = settings.DEFAULT_FAMILY,
) -> dict:
    active, chunks, _vectors = reader.load_family(family)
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
    traps_result: list[dict] = []
    for trap in traps:
        answer_matches: list[dict] = []
        for pattern in trap.absence_patterns:
            answer_matches.extend(_matches(pattern, rows))
        near_misses: list[dict] = []
        seen_near: set[tuple[str, str]] = set()
        for pattern in trap.similar_evidence_patterns:
            for hit in _matches(pattern, rows):
                key = (str(hit.get("chunk_id")), str(hit.get("pattern")))
                if key not in seen_near:
                    seen_near.add(key)
                    near_misses.append(hit)
        status = "valid" if not answer_matches else "invalid"
        traps_result.append(
            {
                "id": trap.id,
                "question": trap.question,
                "status": status,
                "scope": "all_active_structural_chunks_and_documents",
                "absence_patterns": list(trap.absence_patterns),
                "answer_matches": answer_matches,
                "similar_evidence_patterns": list(trap.similar_evidence_patterns),
                "near_misses": near_misses,
                "replacement_required": bool(answer_matches),
            }
        )
    return {
        "schema_version": settings.TRAP_AUDIT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db_path": str(reader.db_path),
        "db_sha256": reader.sha256(),
        "family": family,
        "index_id": active.index_id,
        "chunk_count": len(chunks),
        "document_count": len(coverage),
        "documents": [
            {"source": source, "chunks": count}
            for source, count in coverage.items()
        ],
        "traps": traps_result,
        "all_valid": all(item["status"] == "valid" for item in traps_result),
    }


def render_markdown(audit: dict) -> str:
    lines = [
        "# Trap audit",
        "",
        f"- index_id: `{audit['index_id']}`",
        f"- db_sha256: `{audit['db_sha256']}`",
        f"- chunks: **{audit['chunk_count']}**",
        f"- documents: **{audit['document_count']}**",
        f"- all_valid: **{audit['all_valid']}**",
        "",
        "| trap | status | answer matches | near misses |",
        "|---|---|---:|---:|",
    ]
    for item in audit["traps"]:
        lines.append(
            f"| {item['id']} | {item['status']} | "
            f"{len(item['answer_matches'])} | {len(item['near_misses'])} |"
        )
    lines += ["", "## Documents", ""]
    for item in audit["documents"]:
        lines.append(f"- `{item['source']}`: {item['chunks']} chunks")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Day24 trap questions")
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--trap-dataset", type=Path, default=settings.TRAP_DATASET)
    parser.add_argument("--out", type=Path, default=settings.TRAP_AUDIT)
    parser.add_argument("--markdown", type=Path, default=settings.TRAP_AUDIT_MD)
    parser.add_argument("--family", default=settings.DEFAULT_FAMILY)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if (args.out.exists() or args.markdown.exists()) and not args.force:
        print("ERROR: audit artifacts already exist; use --force to regenerate", file=sys.stderr)
        return 2
    reader = Task21Reader(args.db)
    try:
        audit = audit_traps(reader, load_traps(args.trap_dataset), family=args.family)
    finally:
        reader.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    args.markdown.write_text(render_markdown(audit), encoding="utf-8")
    print(json.dumps({
        "out": str(args.out),
        "all_valid": audit["all_valid"],
        "chunk_count": audit["chunk_count"],
        "document_count": audit["document_count"],
        "index_id": audit["index_id"],
    }, ensure_ascii=False, indent=2))
    return 0 if audit["all_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
