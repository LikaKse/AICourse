"""Offline/live эксперимент Дня 22."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import settings
from evaluation import render_report, summarize
from llm_client import FakeLLM, LLMClient
from models import EvidenceGroup, FactGroup, Question
from rag_pipeline import run_question
from retrieval import IndexRetriever, Retriever
from task21_adapter import Task21Reader


class RunExists(RuntimeError):
    pass


@dataclass
class ExperimentConfig:
    mode: str
    family: str
    top_k: int
    results_dir: Path
    run_id: str | None = None
    fake_llm: bool = True
    max_live_requests: int = settings.HARD_LIVE_REQUEST_LIMIT


def load_dataset(path: Path = settings.DATASET_PATH) -> list[Question]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    questions: list[Question] = []
    for item in payload["questions"]:
        questions.append(
            Question(
                id=item["id"],
                category=item["category"],
                question=item["question"],
                expected_answer=item["expected_answer"],
                expected_source=item["expected_source"],
                expected_section=item["expected_section"],
                evidence_groups=tuple(
                    EvidenceGroup(
                        name=group["name"],
                        all_of=tuple(group.get("all_of", [])),
                        any_of=tuple(group.get("any_of", [])),
                    )
                    for group in item["evidence_groups"]
                ),
                required_facts=tuple(
                    FactGroup(
                        id=fact["id"],
                        all_of=tuple(fact.get("all_of", [])),
                        any_of=tuple(fact.get("any_of", [])),
                    )
                    for fact in item["required_facts"]
                ),
                forbidden=tuple(item.get("forbidden", [])),
                manual_review_if=tuple(item.get("manual_review_if", [])),
                retrieval_scope=item.get("retrieval_scope", "index"),
            )
        )
    if not questions:
        raise ValueError("dataset.json не содержит вопросов")
    return questions


def planned_requests(mode: str, family: str, questions: int) -> int:
    rag_families = 2 if family == "both" else 1
    rag_count = questions * rag_families if mode in {"rag", "both"} else 0
    no_rag_count = questions if mode in {"no-rag", "both"} else 0
    return no_rag_count + rag_count


def _run_dir(results_dir: Path, run_id: str | None) -> Path:
    rid = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = results_dir / f"run_{rid}"
    if path.exists():
        raise RunExists(f"Run уже существует, перезапись запрещена: {path}")
    return path


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


def run_experiment(
    *,
    questions: list[Question],
    reader: Task21Reader,
    embedder,
    llm: LLMClient,
    config: ExperimentConfig,
    retriever: Retriever | None = None,
) -> tuple[Path, dict[str, Any]]:
    families = ("fixed", "structural") if config.family == "both" else (config.family,)
    planned = planned_requests(config.mode, config.family, len(questions))
    if not config.fake_llm and planned > config.max_live_requests:
        raise RuntimeError(
            f"planned_requests={planned} > max_live_requests={config.max_live_requests}"
        )
    run_dir = _run_dir(config.results_dir, config.run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    retriever = retriever or IndexRetriever(reader, embedder)
    results = []
    for question in questions:
        if config.mode in {"no-rag", "both"}:
            results.append(
                run_question(
                    question,
                    mode="no-rag",
                    family="none",
                    retriever=retriever,
                    llm=llm,
                    top_k=config.top_k,
                )
            )
        if config.mode in {"rag", "both"}:
            for family in families:
                results.append(
                    run_question(
                        question,
                        mode="rag",
                        family=family,
                        retriever=retriever,
                        llm=llm,
                        top_k=config.top_k,
                    )
                )
    summary = summarize(results, planned_requests=planned, used_requests=len(results))
    active_info = {
        family: {
            "index_id": active.index_id,
            "build_fingerprint": active.build_fingerprint,
            "chunk_count": active.chunk_count,
        }
        for family, active in (
            (family, reader.active(family)) for family in ("fixed", "structural")
        )
    }
    dataset_bytes = settings.DATASET_PATH.read_bytes()
    run_config = {
        "schema_version": settings.SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_dir.name,
        "mode": config.mode,
        "family": config.family,
        "top_k": config.top_k,
        "model": settings.LLM_MODEL,
        "params": {
            "temperature": settings.LLM_TEMPERATURE,
            "top_p": settings.LLM_TOP_P,
            "max_output_tokens": settings.LLM_MAX_OUTPUT_TOKENS,
            "thinking_level": settings.LLM_THINKING_LEVEL,
        },
        "prompt_version": settings.PROMPT_VERSION,
        "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "task21_db_sha256": reader.sha256(),
        "active_indices": active_info,
        "planned_requests": planned,
        "used_requests": len(results),
        "hard_live_request_limit": settings.HARD_LIVE_REQUEST_LIMIT,
        "fake_llm": config.fake_llm,
        "task21_db": str(reader.db_path),
    }
    _write_json(run_dir / "config.json", run_config)
    (run_dir / "dataset.json").write_bytes(dataset_bytes)
    _write_jsonl(
        run_dir / "retrieval.jsonl",
        [
            {
                "question_id": item.question_id,
                "mode": item.mode,
                "family": item.family,
                "retrieval": None if item.retrieval is None else item.to_dict()["retrieval"],
            }
            for item in results
        ],
    )
    _write_jsonl(run_dir / "answers.jsonl", [item.to_dict() for item in results])
    _write_json(
        run_dir / "evaluation.json",
        {
            "summary": summary,
            "results": [item.to_dict() for item in results],
        },
    )
    _write_json(run_dir / "summary.json", summary)
    (run_dir / "report.md").write_text(render_report(summary, results) + "\n", encoding="utf-8")
    return run_dir, summary


def fake_llm_for(questions: list[Question]) -> FakeLLM:
    from llm_client import scripted_fake_answers

    return FakeLLM(scripted_fake_answers(questions))
