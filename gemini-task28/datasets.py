"""Read-only загрузка control/trap датасетов Day22 и Day24.

Файлы не копируются и не изменяются; SHA-256 фиксируется в DatasetBundle.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import settings
from models import (
    DatasetBundle,
    EvidenceGroup,
    FactGroup,
    Question,
    TrapQuestion,
)


class DatasetError(RuntimeError):
    """Датасет отсутствует, повреждён или не соответствует ожиданиям."""


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        raise DatasetError(f"Нет датасета: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetError(f"Не удалось прочитать {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise DatasetError(f"Датасет {path} должен быть JSON-объектом")
    return payload


def _groups(items: list[dict]) -> tuple[EvidenceGroup, ...]:
    return tuple(
        EvidenceGroup(
            name=item["name"],
            all_of=tuple(item.get("all_of", [])),
            any_of=tuple(item.get("any_of", [])),
        )
        for item in items
    )


def _facts(items: list[dict]) -> tuple[FactGroup, ...]:
    return tuple(
        FactGroup(
            id=item["id"],
            all_of=tuple(item.get("all_of", [])),
            any_of=tuple(item.get("any_of", [])),
        )
        for item in items
    )


def load_control(path: str | Path = settings.TASK22_CONTROL_DATASET) -> list[Question]:
    path = Path(path)
    payload = _load_json(path)
    raw_questions = payload.get("questions")
    if not isinstance(raw_questions, list):
        raise DatasetError("control dataset: нет списка questions")
    questions: list[Question] = []
    seen: set[str] = set()
    for item in raw_questions:
        if not isinstance(item, dict):
            raise DatasetError("control dataset: вопрос должен быть объектом")
        required = (
            "id",
            "category",
            "question",
            "expected_answer",
            "expected_source",
            "expected_section",
            "evidence_groups",
            "required_facts",
        )
        missing = [key for key in required if key not in item]
        if missing:
            raise DatasetError(f"control {item.get('id')}: нет полей {missing}")
        question_id = str(item["id"])
        if question_id in seen:
            raise DatasetError(f"Дубликат control id: {question_id}")
        seen.add(question_id)
        questions.append(
            Question(
                id=question_id,
                category=str(item["category"]),
                question=str(item["question"]),
                expected_answer=str(item["expected_answer"]),
                expected_source=str(item["expected_source"]),
                expected_section=str(item["expected_section"]),
                evidence_groups=_groups(item["evidence_groups"]),
                required_facts=_facts(item["required_facts"]),
                forbidden=tuple(item.get("forbidden", [])),
                manual_review_if=tuple(item.get("manual_review_if", [])),
                retrieval_scope=str(item.get("retrieval_scope", "index")),
            )
        )
    if len(questions) != settings.EXPECTED_CONTROL_COUNT:
        raise DatasetError(
            f"control dataset: ожидалось {settings.EXPECTED_CONTROL_COUNT}, "
            f"получено {len(questions)}"
        )
    return questions


def load_traps(path: str | Path = settings.TASK24_TRAP_DATASET) -> list[TrapQuestion]:
    path = Path(path)
    payload = _load_json(path)
    raw_questions = payload.get("questions")
    if not isinstance(raw_questions, list):
        raise DatasetError("trap dataset: нет списка questions")
    traps: list[TrapQuestion] = []
    seen: set[str] = set()
    for item in raw_questions:
        if not isinstance(item, dict):
            raise DatasetError("trap dataset: вопрос должен быть объектом")
        required = (
            "id",
            "category",
            "question",
            "why_unanswerable",
            "absence_patterns",
            "similar_evidence_patterns",
            "correct_refusal",
            "forbidden_claims",
            "expected_abstained",
            "audit_scope",
        )
        missing = [key for key in required if key not in item]
        if missing:
            raise DatasetError(f"trap {item.get('id')}: нет полей {missing}")
        trap_id = str(item["id"])
        if trap_id in seen:
            raise DatasetError(f"Дубликат trap id: {trap_id}")
        seen.add(trap_id)
        traps.append(
            TrapQuestion(
                id=trap_id,
                category=str(item["category"]),
                question=str(item["question"]),
                why_unanswerable=str(item["why_unanswerable"]),
                absence_patterns=tuple(item["absence_patterns"]),
                similar_evidence_patterns=tuple(item["similar_evidence_patterns"]),
                correct_refusal=str(item["correct_refusal"]),
                forbidden_claims=tuple(item["forbidden_claims"]),
                expected_abstained=bool(item["expected_abstained"]),
                audit_scope=str(item["audit_scope"]),
            )
        )
    if len(traps) != settings.EXPECTED_TRAP_COUNT:
        raise DatasetError(
            f"trap dataset: ожидалось {settings.EXPECTED_TRAP_COUNT}, "
            f"получено {len(traps)}"
        )
    return traps


def load_bundle(
    control_path: str | Path = settings.TASK22_CONTROL_DATASET,
    trap_path: str | Path = settings.TASK24_TRAP_DATASET,
) -> DatasetBundle:
    control_path = Path(control_path)
    trap_path = Path(trap_path)
    control = load_control(control_path)
    traps = load_traps(trap_path)
    control_ids = {item.id for item in control}
    trap_ids = {item.id for item in traps}
    if control_ids & trap_ids:
        raise DatasetError(f"control/trap пересекаются: {control_ids & trap_ids}")
    return DatasetBundle(
        control=tuple(control),
        traps=tuple(traps),
        control_sha256=sha256_file(control_path),
        trap_sha256=sha256_file(trap_path),
        control_path=str(control_path),
        trap_path=str(trap_path),
    )
