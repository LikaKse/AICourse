"""Fail-closed guards for trap and calibration artifacts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import settings
from models import GateThresholds
from task21_reader import Task21Reader


class AuditError(RuntimeError):
    pass


class StaleTrapAuditError(AuditError):
    pass


class StaleCalibrationError(AuditError):
    pass


def _sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise AuditError(f"Нет обязательного артефакта: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise AuditError(f"Битый JSON {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise AuditError(f"{path}: top-level JSON должен быть объектом")
    return payload


def validate_trap_audit(
    audit: dict[str, Any],
    reader: Task21Reader,
    *,
    family: str = settings.DEFAULT_FAMILY,
) -> dict[str, Any]:
    active = reader.active(family)
    current_db_sha = reader.sha256()
    if audit.get("schema_version") != settings.TRAP_AUDIT_SCHEMA_VERSION:
        raise StaleTrapAuditError("Неверная schema_version trap audit")
    if audit.get("family") != family:
        raise StaleTrapAuditError("trap audit относится к другому family")
    if audit.get("index_id") != active.index_id:
        raise StaleTrapAuditError(
            f"trap audit устарел: audit index_id={audit.get('index_id')}, "
            f"active={active.index_id}"
        )
    if audit.get("db_sha256") != current_db_sha:
        raise StaleTrapAuditError(
            "trap audit устарел: DB SHA-256 не совпадает"
        )
    if int(audit.get("chunk_count", -1)) != active.chunk_count:
        raise StaleTrapAuditError(
            f"trap audit chunk_count={audit.get('chunk_count')}, "
            f"active={active.chunk_count}"
        )
    if int(audit.get("document_count", -1)) != active.document_count:
        raise StaleTrapAuditError(
            f"trap audit document_count={audit.get('document_count')}, "
            f"active={active.document_count}"
        )
    if audit.get("all_valid") is not True:
        raise StaleTrapAuditError("trap audit содержит невалидные ловушки")
    return {
        "status": "valid",
        "audit_index_id": audit.get("index_id"),
        "active_index_id": active.index_id,
        "audit_db_sha256": audit.get("db_sha256"),
        "current_db_sha256": current_db_sha,
        "chunk_count": active.chunk_count,
        "document_count": active.document_count,
    }


def validate_calibration_artifacts(
    *,
    calibration_audit: dict[str, Any],
    thresholds: GateThresholds,
    reader: Task21Reader,
    calibration_dataset: Path = settings.CALIBRATION_DATASET,
    calibration_results: Path = settings.CALIBRATION_RESULTS_PATH,
    family: str = settings.DEFAULT_FAMILY,
) -> dict[str, Any]:
    active = reader.active(family)
    current_db_sha = reader.sha256()
    dataset_sha = _sha256_path(calibration_dataset)
    if calibration_audit.get("schema_version") != settings.CALIBRATION_AUDIT_SCHEMA_VERSION:
        raise StaleCalibrationError("Неверная schema_version calibration audit")
    if calibration_audit.get("all_valid") is not True:
        raise StaleCalibrationError("calibration audit содержит ошибки")
    if calibration_audit.get("index_id") != active.index_id:
        raise StaleCalibrationError("calibration audit относится к другому index_id")
    if calibration_audit.get("db_sha256") != current_db_sha:
        raise StaleCalibrationError("calibration audit: DB SHA-256 не совпадает")
    if calibration_audit.get("chunk_count") != active.chunk_count:
        raise StaleCalibrationError("calibration audit: chunk_count не совпадает")
    if calibration_audit.get("document_count") != active.document_count:
        raise StaleCalibrationError("calibration audit: document_count не совпадает")
    if calibration_audit.get("dataset_sha256") != dataset_sha:
        raise StaleCalibrationError("calibration audit: dataset SHA-256 не совпадает")
    if thresholds.calibration_dataset_sha256 != dataset_sha:
        raise StaleCalibrationError("threshold: calibration dataset SHA-256 не совпадает")
    if not calibration_results.is_file():
        raise StaleCalibrationError("Нет calibration_results.json")
    if thresholds.calibration_results_sha256 != _sha256_path(calibration_results):
        raise StaleCalibrationError("threshold: calibration results SHA-256 не совпадает")
    return {
        "status": "valid",
        "active_index_id": active.index_id,
        "db_sha256": current_db_sha,
        "calibration_dataset_sha256": dataset_sha,
        "calibration_results_sha256": thresholds.calibration_results_sha256,
        "sample_size": calibration_audit.get("counts", {}).get("total"),
    }
