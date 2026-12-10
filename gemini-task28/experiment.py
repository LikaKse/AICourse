"""Offline-эксперимент Day28 M1 и запись результатов.

Результаты пишутся только в каталог, переданный вызывающим кодом.
Существующий run_id не перезаписывается.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import settings
from metrics import render_report, summarize
from models import Question, QuestionResult, TrapQuestion
from pipeline import RAGPipeline
from task21_reader import Task21Reader


class RunExists(RuntimeError):
    """Run с таким id уже существует; перезапись запрещена."""


@dataclass(frozen=True)
class ExperimentConfig:
    run_id: str | None = None
    results_dir: Path = settings.RESULTS_DIR
    context_size: int = settings.DEFAULT_CONTEXT_SIZE
    max_output_tokens: int = settings.DEFAULT_MAX_OUTPUT_TOKENS
    safety_margin: int = settings.DEFAULT_SAFETY_MARGIN
    top_k: int = settings.DEFAULT_TOP_K
    seed: int = 42


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _run_dir(config: ExperimentConfig) -> Path:
    run_id = config.run_id or f"run_{_utc_stamp()}"
    path = Path(config.results_dir) / run_id
    if path.exists():
        raise RunExists(f"Run уже существует; перезапись запрещена: {path}")
    return path


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def run_experiment(
    *,
    control: list[Question],
    traps: list[TrapQuestion],
    pipeline: RAGPipeline,
    config: ExperimentConfig,
    reader: Task21Reader | None = None,
    dataset_info: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    run_dir = _run_dir(config)
    run_dir.mkdir(parents=True, exist_ok=False)
    results: list[QuestionResult] = []

    for question in control:
        results.append(
            pipeline.run(
                question_id=question.id,
                question=question.question,
                question_set="control",
                top_k=config.top_k,
            )
        )
    for trap in traps:
        results.append(
            pipeline.run(
                question_id=trap.id,
                question=trap.question,
                question_set="trap",
                top_k=config.top_k,
            )
        )

    control_results = [item for item in results if item.question_set == "control"]
    trap_results = [item for item in results if item.question_set == "trap"]
    summary = summarize(
        control_results=control_results,
        trap_results=trap_results,
        control=control,
        traps=traps,
    )
    config_payload: dict[str, Any] = {
        "schema_version": settings.SCHEMA_VERSION,
        "run_id": run_dir.name,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "context_size": config.context_size,
        "max_output_tokens": config.max_output_tokens,
        "safety_margin": config.safety_margin,
        "top_k": config.top_k,
        "seed": config.seed,
        "backend_id": getattr(pipeline.backend, "backend_id", "unknown"),
        "model": "not-run-in-M1",
        "deterministic_fake_tokenizer": True,
    }
    if dataset_info:
        config_payload.update(dataset_info)
    if reader is not None:
        config_payload["db_sha256"] = reader.sha256()
        config_payload["active_index"] = reader.active().index_id
        config_payload["build_fingerprint"] = reader.active().build_fingerprint

    _write_json(run_dir / "config.json", config_payload)
    (run_dir / "results.jsonl").write_text(
        "\n".join(
            json.dumps(item.to_dict(), ensure_ascii=False) for item in results
        )
        + "\n",
        encoding="utf-8",
    )
    _write_json(run_dir / "summary.json", summary)
    (run_dir / "report.md").write_text(
        render_report(summary), encoding="utf-8"
    )
    return run_dir, summary
