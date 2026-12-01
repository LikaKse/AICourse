"""Статистика размеров и структурных нарушений."""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from corpus import load_documents, load_manifest
from models import ChunkRecord, Document, Span
from normalize import union_length
from storage import IndexStore

MAX_SIZE_BINS = [0, 200, 400, 600, 800, 1000, 1200, 10**9]


def _percentile(values: list[int], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(ordered[lo])
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo))


def size_stats(values: list[int]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": 0, "max": 0, "mean": 0, "median": 0, "p10": 0, "p25": 0, "p75": 0, "p90": 0, "p95": 0, "stdev": 0}
    return {
        "count": len(values),
        "min": min(values),
        "max": max(values),
        "mean": round(sum(values) / len(values), 2),
        "median": round(_percentile(values, 0.5), 2),
        "p10": round(_percentile(values, 0.10), 2),
        "p25": round(_percentile(values, 0.25), 2),
        "p75": round(_percentile(values, 0.75), 2),
        "p90": round(_percentile(values, 0.90), 2),
        "p95": round(_percentile(values, 0.95), 2),
        "stdev": round((sum((value - sum(values) / len(values)) ** 2 for value in values) / len(values)) ** 0.5, 2),
    }


def histogram(values: list[int]) -> list[dict[str, int]]:
    counts = Counter()
    for value in values:
        for idx in range(len(MAX_SIZE_BINS) - 1):
            if MAX_SIZE_BINS[idx] <= value < MAX_SIZE_BINS[idx + 1]:
                counts[idx] += 1
                break
    result = []
    for idx in range(len(MAX_SIZE_BINS) - 1):
        lo, hi = MAX_SIZE_BINS[idx], MAX_SIZE_BINS[idx + 1]
        label = f"{lo}-{hi}" if hi < 10**9 else f"{lo}+"
        result.append({"bucket": label, "count": counts[idx]})
    return result


def _overlaps(start: int, end: int, span: Span) -> bool:
    return start < span.end and end > span.start


def _contains(record: ChunkRecord, span: Span) -> bool:
    return record.char_start <= span.start and record.char_end >= span.end


def _anchor_preserved(record: ChunkRecord, span: Span, document: Document) -> bool:
    if _contains(record, span):
        return True
    anchor = document.text[span.anchor_start:span.anchor_end].strip()
    if not anchor:
        return False
    compact = " ".join(anchor.split())
    haystack = " ".join((record.text + "\n" + record.context_header).split())
    return bool(compact and compact in haystack)


def _span_kind(span: Span) -> str:
    if span.kind == "class":
        return "function"
    return span.kind


def analyze_document(document: Document, records: list[ChunkRecord], max_chars: int) -> dict[str, Any]:
    if not records:
        return {
            "boundary_events": 0,
            "unique_spans_broken": 0,
            "overlap_rescued": 0,
            "context_loss": 0,
            "forced_splits": 0,
            "forced_with_context": 0,
            "forced_without_context": 0,
            "avoidable_violations": 0,
            "fragments_without_anchor": 0,
            "code_without_signature": 0,
            "heading_not_in_text": 0,
            "context_header_coverage": 0.0,
            "no_heading_context": 0,
            "by_kind": {},
            "char_coverage": 0.0,
            "overlap_ratio": 0.0,
            "total_chunk_chars": 0,
            "union_chars": 0,
        }
    code_spans = [] if document.format == "python" else list(document.structure.code)
    spans = list(document.structure.sentences) + list(document.structure.functions) + list(document.structure.tables) + list(document.structure.lists) + code_spans
    boundaries = sorted({record.char_end for record in records if 0 < record.char_end < document.char_count})
    by_kind: dict[str, dict[str, int]] = {}
    broken_spans: set[str] = set()
    boundary_events = 0
    overlap_rescued: set[str] = set()
    context_loss: set[str] = set()
    forced: set[str] = set()
    forced_with_context: set[str] = set()
    forced_without_context: set[str] = set()
    for span in spans:
        kind = _span_kind(span)
        bucket = by_kind.setdefault(
            kind,
            {"boundary_events": 0, "unique_spans_broken": 0, "overlap_rescued": 0, "context_loss": 0, "forced_splits": 0},
        )
        cut_boundaries = [b for b in boundaries if span.start < b < span.end]
        if not cut_boundaries:
            continue
        broken_spans.add(span.span_id)
        bucket["unique_spans_broken"] += 1
        boundary_events += len(cut_boundaries)
        bucket["boundary_events"] += len(cut_boundaries)
        full = any(_contains(record, span) for record in records)
        anchor = any(_anchor_preserved(record, span, document) for record in records)
        if full:
            overlap_rescued.add(span.span_id)
            bucket["overlap_rescued"] += 1
        if not full and not anchor:
            context_loss.add(span.span_id)
            bucket["context_loss"] += 1
        if span.length > max_chars:
            forced.add(span.span_id)
            bucket["forced_splits"] += 1
            if anchor:
                forced_with_context.add(span.span_id)
            else:
                forced_without_context.add(span.span_id)

    fragments_without_anchor: set[str] = set()
    code_without_signature: set[str] = set()
    for record in records:
        for span in spans:
            if _span_kind(span) not in {"function", "table", "list", "code"}:
                continue
            if _overlaps(record.char_start, record.char_end, span) and not _anchor_preserved(record, span, document):
                fragments_without_anchor.add(record.chunk_id)
                if _span_kind(span) in {"function", "code"}:
                    code_without_signature.add(record.chunk_id)

    avoidable = {
        span_id
        for span_id in context_loss
        if span_id not in forced
    }
    intervals = [(record.char_start, record.char_end) for record in records]
    unique_chars = union_length(intervals)
    total_chars = sum(max(0, record.char_end - record.char_start) for record in records)
    coverage = unique_chars / document.char_count if document.char_count else 0.0
    repeated = max(0, total_chars - unique_chars)
    overlap_ratio = repeated / unique_chars if unique_chars else 0.0

    heading_in_text = 0
    context_header = 0
    no_heading_context = 0
    for record in records:
        has_heading = any(
            _overlaps(record.char_start, record.char_end, heading)
            for heading in document.structure.headings
        )
        if has_heading:
            heading_in_text += 1
        if record.context_header.strip():
            context_header += 1
        if not has_heading and not record.context_header.strip() and not record.section_path:
            no_heading_context += 1

    return {
        "boundary_events": boundary_events,
        "unique_spans_broken": len(broken_spans),
        "overlap_rescued": len(overlap_rescued),
        "context_loss": len(context_loss),
        "forced_splits": len(forced),
        "forced_with_context": len(forced_with_context),
        "forced_without_context": len(forced_without_context),
        "avoidable_violations": len(avoidable),
        "fragments_without_anchor": len(fragments_without_anchor),
        "code_without_signature": len(code_without_signature),
        "by_kind": by_kind,
        "char_coverage": round(coverage, 6),
        "overlap_ratio": round(overlap_ratio, 6),
        "total_chunk_chars": total_chars,
        "union_chars": unique_chars,
        "heading_not_in_text": len(records) - heading_in_text,
        "context_header_coverage": round(context_header / len(records), 6),
        "no_heading_context": no_heading_context,
    }


def analyze_family(store: IndexStore, family: str, documents: list[Document] | None = None, index_id: str | None = None) -> dict[str, Any]:
    from pipeline import config_for

    documents = documents or load_documents()
    doc_by_id = {doc.document_id: doc for doc in documents}
    index_id = index_id or store.resolve_active(family)
    records = store.read_chunks_by_build(index_id)
    cfg = config_for(family)
    max_chars = cfg.chunk_size
    by_doc: dict[str, list[ChunkRecord]] = {}
    for record in records:
        by_doc.setdefault(record.document_id, []).append(record)

    aggregate = {
        "boundary_events": 0,
        "unique_spans_broken": 0,
        "overlap_rescued": 0,
        "context_loss": 0,
        "forced_splits": 0,
        "forced_with_context": 0,
        "forced_without_context": 0,
        "avoidable_violations": 0,
        "fragments_without_anchor": 0,
        "code_without_signature": 0,
        "char_coverage": 0.0,
        "overlap_ratio": 0.0,
        "heading_not_in_text": 0,
        "no_heading_context": 0,
        "context_header_coverage": 0.0,
        "total_chunk_chars": 0,
        "union_chars": 0,
    }
    per_document = {}
    total_doc_chars = 0
    for document_id, doc_records in sorted(by_doc.items()):
        document = doc_by_id.get(document_id)
        if not document:
            continue
        metrics = analyze_document(document, doc_records, max_chars)
        per_document[document.source] = metrics
        total_doc_chars += document.char_count
        for key in (
            "boundary_events", "unique_spans_broken", "overlap_rescued",
            "context_loss", "forced_splits", "forced_with_context",
            "forced_without_context", "avoidable_violations",
            "fragments_without_anchor", "code_without_signature", "heading_not_in_text",
            "no_heading_context", "total_chunk_chars", "union_chars",
        ):
            aggregate[key] += metrics[key]
    if total_doc_chars:
        aggregate["char_coverage"] = round(aggregate["union_chars"] / total_doc_chars, 6)
    if aggregate["union_chars"]:
        aggregate["overlap_ratio"] = round(
            (aggregate["total_chunk_chars"] - aggregate["union_chars"]) / aggregate["union_chars"], 6
        )
    if records:
        aggregate["context_header_coverage"] = round(
            sum(1 for record in records if record.context_header.strip()) / len(records), 6
        )

    sizes = [record.size_chars for record in records]
    return {
        "index_id": index_id,
        "family": family,
        "chunks": len(records),
        "documents": len(by_doc),
        "size_chars": size_stats(sizes),
        "histogram": histogram(sizes),
        "metrics": aggregate,
        "per_document": per_document,
        "config": cfg.config_dict(),
    }


def context_quality_key(metrics: dict[str, Any]) -> tuple[int, int, int]:
    """Меньше — лучше: avoidable, context_loss, затем unique_spans_broken."""
    return (
        int(metrics.get("avoidable_violations", 0)),
        int(metrics.get("context_loss", 0)),
        int(metrics.get("unique_spans_broken", 0)),
    )


def context_winner(fixed: dict[str, Any], structural: dict[str, Any]) -> str:
    fixed_key = context_quality_key(fixed)
    structural_key = context_quality_key(structural)
    if fixed_key == structural_key:
        return "tie"
    return "structural" if structural_key < fixed_key else "fixed"


def compare_active(store: IndexStore) -> dict[str, Any]:
    manifest = load_manifest()
    documents = load_documents(manifest)
    result = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": manifest["totals"],
        "model": {
            "name": manifest.get("model", "intfloat/multilingual-e5-small"),
            "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
            "dim": 384,
            "max_seq_length": 512,
            "token_budget": 508,
        },
        "indexes": {},
    }
    for family in ("fixed", "structural"):
        result["indexes"][family] = analyze_family(store, family, documents)
    fixed = result["indexes"]["fixed"]["metrics"]
    structural = result["indexes"]["structural"]["metrics"]
    result["comparison"] = {
        "deltas": {
            key: {
                "fixed": fixed.get(key, 0),
                "structural": structural.get(key, 0),
                "difference": round(structural.get(key, 0) - fixed.get(key, 0), 6),
            }
            for key in (
                "boundary_events", "unique_spans_broken", "overlap_rescued",
                "context_loss", "forced_splits", "avoidable_violations",
                "fragments_without_anchor", "char_coverage", "overlap_ratio",
            )
        },
        "better_context": context_winner(fixed, structural),
        "better_coverage": (
            "tie"
            if fixed.get("char_coverage", 0) == structural.get("char_coverage", 0)
            else ("structural" if structural.get("char_coverage", 0) > fixed.get("char_coverage", 0) else "fixed")
        ),
    }
    return result


def render_markdown(data: dict[str, Any]) -> str:
    corpus = data["corpus"]
    fixed = data["indexes"]["fixed"]
    structural = data["indexes"]["structural"]
    lines = [
        "# Сравнение стратегий chunking",
        "",
        f"Сгенерировано: `{data['generated_at']}`",
        "",
        "## Корпус",
        "",
        f"- документов: **{corpus['documents']}**",
        f"- слов: **{corpus['words']}**",
        f"- символов: **{corpus['chars']}**",
        f"- непустых строк: **{corpus['nonblank_lines']}**",
        f"- непустых строк Python-кода: **{corpus['code_nonblank_lines']}**",
        f"- word-эквивалентных страниц: **{corpus['word_equivalent_pages']}**",
        f"- format-aware страниц: **{corpus['format_aware_pages']}**",
        "",
        "## Размеры чанков",
        "",
        "| Метрика | Fixed | Structural |",
        "|---|---:|---:|",
    ]
    for key in ("count", "min", "max", "mean", "median", "p10", "p25", "p75", "p90", "p95", "stdev"):
        lines.append(f"| {key} | {fixed['size_chars'].get(key, 0)} | {structural['size_chars'].get(key, 0)} |")
    lines += [
        "",
        "## Структурные метрики",
        "",
        "| Метрика | Fixed | Structural |",
        "|---|---:|---:|",
    ]
    metric_keys = [
        "boundary_events", "unique_spans_broken", "overlap_rescued", "context_loss",
        "forced_splits", "forced_with_context", "forced_without_context",
        "avoidable_violations", "fragments_without_anchor", "code_without_signature", "char_coverage",
        "overlap_ratio", "heading_not_in_text", "no_heading_context",
        "context_header_coverage",
    ]
    for key in metric_keys:
        lines.append(f"| {key} | {fixed['metrics'].get(key, 0)} | {structural['metrics'].get(key, 0)} |")
    lines += [
        "",
        "## Распределение размеров",
        "",
        "| Bucket | Fixed | Structural |",
        "|---|---:|---:|",
    ]
    fixed_hist = {item["bucket"]: item["count"] for item in fixed["histogram"]}
    structural_hist = {item["bucket"]: item["count"] for item in structural["histogram"]}
    for bucket in fixed_hist:
        lines.append(f"| {bucket} | {fixed_hist[bucket]} | {structural_hist.get(bucket, 0)} |")
    lines += [
        "",
        "## Вывод",
        "",
        f"По фактическим метрикам лучше сохраняет контекст: **{data['comparison']['better_context']}**.",
        "Значения выше рассчитаны по текущему корпусу и не являются заранее заданными.",
        "",
        "`boundary_events` считает границы, `unique_spans_broken` — уникальные блоки;",
        "`overlap_rescued` — блоки, разорванные границей, но целиком сохранённые хотя бы в одном чанке;",
        "`context_loss` — блоки без полного вхождения и без якоря/заголовка.",
        "`better_context` возвращает `tie`, если ключи качества равны;",
        "порядок сравнения: `avoidable_violations`, `context_loss`, `unique_spans_broken`.",
        "Structural `overlap_ratio` может быть > 0 из-за повторённых заголовков/разделителей",
        "таблиц и intro списков; это не overlap окон, как у fixed.",
        "",
    ]
    return "\n".join(lines)


def write_index_manifest(store: IndexStore, out_dir: Path) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "database": str(store.path),
    }
    for family in ("fixed", "structural"):
        builds = store.list_indexes(family)
        try:
            active = store.resolve_active(family)
        except Exception:
            active = None
        payload[family] = {
            "active_index_id": active,
            "history": [
                {
                    "index_id": item["index_id"],
                    "status": item["status"],
                    "build_fingerprint": item["build_fingerprint"],
                    "created_at": item["created_at"],
                    "chunk_count": item["chunk_count"],
                    "document_count": item["document_count"],
                }
                for item in builds
            ],
        }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index_manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def write_comparison(store: IndexStore, out_dir: Path) -> dict[str, Any]:
    data = compare_active(store)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "comparison.md").write_text(render_markdown(data) + "\n", encoding="utf-8")
    return data
