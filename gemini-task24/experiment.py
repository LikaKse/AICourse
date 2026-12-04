"""Offline Day24 experiment runner and artifact writer."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import settings
from answer_pipeline import run_question
from guards import AuditError, load_json
from llm_client import LLMClient
from metrics import control_metrics, render_report, trap_metrics
from models import (
    AnswerEnvelope,
    ClaimAudit,
    ControlQuestion,
    GateThresholds,
    QuestionResult24,
    QuoteRef,
    QuoteVerification,
    SourceRef,
    TrapQuestion,
)
from retrieval import VectorRetriever
from semantic_review import build_review_template
from task21_reader import Task21Reader


class RunExists(RuntimeError):
    pass


@dataclass
class ExperimentConfig:
    run_id: str | None = None
    family: str = settings.DEFAULT_FAMILY
    top_k: int = settings.TOP_K
    raw_k: int = settings.RAW_K
    results_dir: Path = settings.RESULTS_DIR
    provider: str = settings.FAKE_PROVIDER


def _sha_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_control(path: Path = settings.CONTROL_DATASET) -> list[ControlQuestion]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    result: list[ControlQuestion] = []
    for item in payload["questions"]:
        result.append(
            ControlQuestion(
                id=item["id"],
                category=item.get("category", ""),
                question=item["question"],
                expected_answer=item["expected_answer"],
                expected_source=item["expected_source"],
                expected_section=item["expected_section"],
                evidence_groups=tuple(item.get("evidence_groups", [])),
                required_facts=tuple(item.get("required_facts", [])),
                forbidden=tuple(item.get("forbidden", [])),
            )
        )
    return result


def load_traps(path: Path = settings.TRAP_DATASET) -> list[TrapQuestion]:
    from scripts.audit_traps import load_traps as _load

    return _load(path)


def _run_dir(results_dir: Path, run_id: str | None) -> Path:
    rid = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = results_dir / f"run_{rid}"
    if path.exists():
        raise RunExists(f"Run уже существует, перезапись запрещена: {path}")
    return path


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


def run_experiment(
    *,
    control_questions: list[ControlQuestion],
    traps: list[TrapQuestion],
    reader: Task21Reader,
    embedder,
    llm: LLMClient,
    config: ExperimentConfig,
    thresholds: GateThresholds,
    trap_audit: dict[str, Any],
    calibration_audit: dict[str, Any],
    calibration_results: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    run_dir = _run_dir(config.results_dir, config.run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    retriever = VectorRetriever(reader, embedder)
    active = reader.active(config.family)
    db_sha_before = reader.sha256()
    results = []
    retrieval_rows: list[dict] = []
    for question in control_questions:
        evidence = retriever.retrieve(
            question.question,
            config.family,
            raw_k=config.raw_k,
            top_k=config.top_k,
        )
        retrieval_rows.append(
            {
                "question_id": question.id,
                "question_set": "control",
                "evidence": [item.to_dict() for item in evidence],
            }
        )
        results.append(
            run_question(
                question_id=question.id,
                question=question.question,
                question_set="control",
                evidence=evidence,
                llm=llm,
                thresholds=thresholds,
                top_k=config.top_k,
            )
        )
    for trap in traps:
        evidence = retriever.retrieve(
            trap.question,
            config.family,
            raw_k=config.raw_k,
            top_k=config.top_k,
        )
        retrieval_rows.append(
            {
                "question_id": trap.id,
                "question_set": "trap",
                "evidence": [item.to_dict() for item in evidence],
            }
        )
        results.append(
            run_question(
                question_id=trap.id,
                question=trap.question,
                question_set="trap",
                evidence=evidence,
                llm=llm,
                thresholds=thresholds,
                top_k=config.top_k,
            )
        )
    control = control_metrics(results)
    traps_metrics = trap_metrics(results, traps)
    db_sha_after = reader.sha256()
    if db_sha_before != db_sha_after:
        raise AuditError("DB SHA-256 изменился во время прогона")
    config_payload = {
        "schema_version": settings.SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_dir.name,
        "family": config.family,
        "top_k": config.top_k,
        "raw_k": config.raw_k,
        "provider": config.provider,
        "fake_llm": True,
        "live_requests": 0,
        "db_path": str(reader.db_path),
        "db_sha256": db_sha_before,
        "active_index_id": active.index_id,
        "active_index": {
            "index_id": active.index_id,
            "build_fingerprint": active.build_fingerprint,
            "chunk_count": active.chunk_count,
            "document_count": active.document_count,
        },
        "dataset_sha256": {
            "control": _sha_path(settings.CONTROL_DATASET),
            "traps": _sha_path(settings.TRAP_DATASET),
            "calibration": _sha_path(settings.CALIBRATION_DATASET),
            "trap_audit": _sha_path(settings.TRAP_AUDIT),
            "calibration_audit": _sha_path(settings.CALIBRATION_AUDIT),
            "threshold": _sha_path(settings.THRESHOLD_PATH),
            "calibration_results": _sha_path(settings.CALIBRATION_RESULTS_PATH),
        },
        "threshold": {
            "cosine_threshold": thresholds.cosine_threshold,
            "anchor_threshold": thresholds.anchor_threshold,
            "min_supporting_chunks": thresholds.min_supporting_chunks,
            "warning": thresholds.warning,
        },
        "prompt_version": settings.PROMPT_VERSION,
        "normalizer_version": settings.NORMALIZER_VERSION,
        "anchor_policy_version": settings.ANCHOR_POLICY_VERSION,
        "claim_splitter_version": settings.CLAIM_SPLITTER_VERSION,
        "trap_audit_guard": {
            "audit_index_id": trap_audit.get("index_id"),
            "active_index_id": active.index_id,
            "audit_db_sha256": trap_audit.get("db_sha256"),
            "current_db_sha256": db_sha_before,
            "chunk_count": trap_audit.get("chunk_count"),
            "document_count": trap_audit.get("document_count"),
        },
        "calibration": {
            "sample_size": calibration_results.get("sample_size"),
            "selected": calibration_results.get("selected"),
            "warning": calibration_results.get("warning"),
            "dataset_sha256": calibration_audit.get("dataset_sha256"),
        },
    }
    _write_json(run_dir / "config.json", config_payload)
    _write_jsonl(run_dir / "retrieval.jsonl", retrieval_rows)
    _write_jsonl(run_dir / "answers.jsonl", [item.to_dict() for item in results])
    _write_jsonl(
        run_dir / "quote_verification.jsonl",
        [
            {
                "question_id": item.question_id,
                "quotes": [quote.to_dict() for quote in item.envelope.quotes],
                "rejected_quotes": item.envelope.rejected_quotes,
            }
            for item in results
        ],
    )
    _write_jsonl(
        run_dir / "claim_audit.jsonl",
        [
            {
                "question_id": item.question_id,
                "claims": [claim.to_dict() for claim in item.envelope.claims],
                "semantic_status": control["semantic"]["status"]
                if item.question_set == "control"
                else "not_applicable",
            }
            for item in results
        ],
    )
    _write_json(run_dir / "metrics_control.json", control)
    _write_json(run_dir / "metrics_traps.json", traps_metrics)
    summary = {
        "run_id": run_dir.name,
        "control": control,
        "traps": traps_metrics,
        "trap_audit": {
            "all_valid": trap_audit.get("all_valid"),
            "index_id": trap_audit.get("index_id"),
            "chunk_count": trap_audit.get("chunk_count"),
            "document_count": trap_audit.get("document_count"),
        },
        "calibration": {
            "sample_size": calibration_results.get("sample_size"),
            "selected": calibration_results.get("selected"),
            "warning": calibration_results.get("warning"),
        },
        "fully_supported_answer_rate": control["semantic"]["answer_level"][
            "fully_supported_answer_rate"
        ],
        "semantic_status": control["semantic"]["status"],
    }
    _write_json(run_dir / "summary.json", summary)
    review_template = build_review_template(results, run_id=run_dir.name)
    _write_json(run_dir / "semantic_review_template.json", review_template)
    report = render_report(
        config=config_payload,
        control=control,
        traps=traps_metrics,
        results=results,
        trap_audit=trap_audit,
        calibration=calibration_results,
    )
    (run_dir / "report.md").write_text(report + "\n", encoding="utf-8")
    return run_dir, summary


def _verification_from_dict(item: dict) -> QuoteVerification:
    return QuoteVerification(
        matched=bool(item["matched"]),
        reason=str(item["reason"]),
        coordinate_space=str(item["coordinate_space"]),
        normalized_match_start=item.get("normalized_match_start"),
        normalized_match_end=item.get("normalized_match_end"),
        quote_sha256=str(item["quote_sha256"]),
        chunk_text_sha256=str(item["chunk_text_sha256"]),
        normalized_chunk_sha256=str(item["normalized_chunk_sha256"]),
        diagnostic_similarity=item.get("diagnostic_similarity"),
    )


def result_from_dict(item: dict) -> QuestionResult24:
    envelope = item["envelope"]
    sources = [SourceRef(**source) for source in envelope.get("sources", [])]
    quotes = [
        QuoteRef(
            quote_id=quote["quote_id"],
            text=quote["text"],
            source_label=quote["source_label"],
            source=quote["source"],
            section=quote["section"],
            chunk_id=quote["chunk_id"],
            verification=_verification_from_dict(quote["verification"]),
        )
        for quote in envelope.get("quotes", [])
    ]
    claims = [
        ClaimAudit(
            claim_id=claim["claim_id"],
            text=claim["text"],
            answer_char_start=claim.get("answer_char_start"),
            answer_char_end=claim.get("answer_char_end"),
            claim_sha256=claim["claim_sha256"],
            supporting_quote_ids=list(claim.get("supporting_quote_ids", [])),
            auto_verdict_proxy=claim.get("auto_verdict_proxy", "not_reviewable"),
            manual_verdict=claim.get("manual_verdict"),
            reviewer=claim.get("reviewer"),
            notes=claim.get("notes", ""),
            reason=claim.get("reason", ""),
        )
        for claim in envelope.get("claims", [])
    ]
    answer_envelope = AnswerEnvelope(
        schema_version=envelope["schema_version"],
        question_id=envelope["question_id"],
        question=envelope["question"],
        answer=envelope["answer"],
        sources=sources,
        quotes=quotes,
        rejected_quotes=list(envelope.get("rejected_quotes", [])),
        claims=claims,
        abstained=bool(envelope["abstained"]),
        abstention=envelope.get("abstention"),
        retrieval=envelope.get("retrieval", {}),
        validation=envelope.get("validation", {}),
        generation=envelope.get("generation", {}),
    )
    return QuestionResult24(
        question_id=item["question_id"],
        question_set=item["question_set"],
        question=item["question"],
        envelope=answer_envelope,
        error=item.get("error"),
        trap_classification=item.get("trap_classification"),
        trap_subtype=item.get("trap_subtype"),
        semantic_answer_verdict=item.get("semantic_answer_verdict"),
    )


def load_results(run_dir: Path) -> list[QuestionResult24]:
    path = run_dir / "answers.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"Нет answers.jsonl: {path}")
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [result_from_dict(row) for row in rows]
