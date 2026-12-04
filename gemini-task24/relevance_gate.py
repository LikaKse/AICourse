"""Relevance gate with cosine threshold and conservative anchor coverage."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import settings
from models import GateDecision, GateThresholds, RetrievedEvidence

TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9_./-]+")

STOPWORDS = {
    "что", "как", "какие", "какой", "какая", "какое", "где", "почему", "при",
    "в", "на", "по", "и", "с", "для", "это", "этот", "эта", "эти", "или",
    "а", "но", "же", "ли", "бы", "из", "от", "до", "за", "над", "под", "о",
    "об", "обо", "у", "к", "ко", "не", "ни", "то", "так", "там", "тут",
    "the", "what", "which", "is", "are", "a", "an", "of", "to", "in", "on",
    "and", "or", "for", "with", "how", "why", "where",
}

RU_ENDINGS = (
    "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими", "ах", "ях",
    "ов", "ев", "ая", "яя", "ое", "ее", "ые", "ие", "ой", "ей", "ую",
    "юю", "ом", "ем", "ых", "их", "ый", "ий", "а", "я", "ы", "и", "е",
    "у", "ю", "о", "ь",
)


def normalize_token(raw: str) -> str:
    return raw.strip(".,:;!?()[]{}«»\"'").casefold()


def tokenize(text: str) -> list[str]:
    result: list[str] = []
    for match in TOKEN_RE.finditer(text):
        token = normalize_token(match.group(0))
        if token:
            result.append(token)
    return result


def is_number(token: str) -> bool:
    return bool(token) and all(char.isdigit() or char == "." for char in token) and any(
        char.isdigit() for char in token
    )


def is_identifier(token: str) -> bool:
    if token in {"", "-", ".", "/"}:
        return False
    if is_number(token):
        return False
    if any(char in token for char in "_/-"):
        return True
    if "." in token:
        return True
    if token.isascii() and any(char.isupper() for char in token) and any(
        char.islower() for char in token
    ):
        return True
    return False


def anchor_type(token: str) -> str:
    if is_number(token):
        return "number"
    if is_identifier(token):
        return "identifier"
    if len(token) < 5:
        return "short"
    return "word"


def strip_ru_ending(token: str) -> str:
    for ending in RU_ENDINGS:
        if token.endswith(ending) and len(token) - len(ending) >= 4:
            return token[: -len(ending)]
    return token


def anchor_matches(anchor: str, chunk_token: str) -> bool:
    kind = anchor_type(anchor)
    if kind in {"number", "identifier", "short"}:
        return anchor == chunk_token
    if anchor == chunk_token:
        return True
    return strip_ru_ending(anchor) == strip_ru_ending(chunk_token)


def extract_anchors(question: str) -> list[dict[str, object]]:
    seen: set[str] = set()
    anchors: list[dict[str, object]] = []
    for token in tokenize(question):
        if token in seen or token in STOPWORDS:
            continue
        if len(token) < 2 and not is_number(token):
            continue
        seen.add(token)
        kind = anchor_type(token)
        weight = 2 if kind in {"number", "identifier"} else 1
        anchors.append({"token": token, "kind": kind, "weight": weight})
    return anchors


def anchor_coverage(
    question: str,
    evidence: list[RetrievedEvidence],
) -> tuple[float, int, int, list[dict[str, object]]]:
    anchors = extract_anchors(question)
    if not anchors:
        return 0.0, 0, 0, []
    chunk_tokens: set[str] = set()
    for item in evidence:
        chunk_tokens.update(tokenize(item.chunk.text))
    total_weight = sum(int(anchor["weight"]) for anchor in anchors)
    matched_weight = 0
    matched_count = 0
    debug: list[dict[str, object]] = []
    for anchor in anchors:
        token = str(anchor["token"])
        match = next((candidate for candidate in chunk_tokens if anchor_matches(token, candidate)), None)
        ok = match is not None
        if ok:
            matched_weight += int(anchor["weight"])
            matched_count += 1
        debug.append(
            {
                "token": token,
                "kind": anchor["kind"],
                "weight": anchor["weight"],
                "matched": ok,
                "chunk_token": match,
            }
        )
    coverage = matched_weight / total_weight if total_weight else 0.0
    return coverage, matched_count, len(anchors), debug


def evaluate_gate(
    question: str,
    evidence: list[RetrievedEvidence],
    thresholds: GateThresholds,
    *,
    top_k: int = settings.TOP_K,
) -> GateDecision:
    evidence = evidence[:top_k]
    if not evidence:
        return GateDecision(
            passed=False,
            reason="empty_context",
            top1_score=None,
            top2_score=None,
            mean_top_k=None,
            support_count=0,
            anchor_coverage=0.0,
            anchors_total=len(extract_anchors(question)),
            anchors_matched=0,
        )
    scores = [item.score for item in evidence]
    top1 = scores[0]
    top2 = scores[1] if len(scores) > 1 else None
    mean = sum(scores) / len(scores)
    support_count = sum(1 for score in scores if score >= thresholds.cosine_threshold)
    coverage, matched, total, debug = anchor_coverage(question, evidence)
    if top1 < thresholds.cosine_threshold:
        passed, reason = False, "low_top1"
    elif coverage < thresholds.anchor_threshold:
        passed, reason = False, "low_anchor_coverage"
    elif support_count < thresholds.min_supporting_chunks:
        passed, reason = False, "insufficient_support"
    else:
        passed, reason = True, "pass"
    return GateDecision(
        passed=passed,
        reason=reason,
        top1_score=top1,
        top2_score=top2,
        mean_top_k=mean,
        support_count=support_count,
        anchor_coverage=coverage,
        anchors_total=total,
        anchors_matched=matched,
        anchor_debug=debug,
        scores=scores,
    )


class ThresholdArtifactError(RuntimeError):
    pass


def load_thresholds(path: str | Path = settings.THRESHOLD_PATH) -> GateThresholds:
    path = Path(path)
    if not path.is_file():
        raise ThresholdArtifactError(f"Нет threshold-артефакта: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ThresholdArtifactError(f"Битый threshold JSON: {exc}") from exc
    required = (
        "schema_version",
        "cosine_threshold",
        "anchor_threshold",
        "min_supporting_chunks",
        "calibration_dataset_sha256",
        "calibration_results_sha256",
    )
    missing = [key for key in required if key not in payload]
    if missing:
        raise ThresholdArtifactError(f"В threshold нет полей: {missing}")
    if payload["schema_version"] != settings.THRESHOLD_SCHEMA_VERSION:
        raise ThresholdArtifactError("Неверная schema_version threshold")
    try:
        cosine = float(payload["cosine_threshold"])
        anchor = float(payload["anchor_threshold"])
        min_chunks = int(payload["min_supporting_chunks"])
    except (TypeError, ValueError) as exc:
        raise ThresholdArtifactError(f"Некорректные threshold-значения: {exc}") from exc
    for name, value in (("cosine_threshold", cosine), ("anchor_threshold", anchor)):
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ThresholdArtifactError(f"{name} вне [0,1] или NaN/Inf: {value}")
    if min_chunks < 1:
        raise ThresholdArtifactError("min_supporting_chunks должен быть >= 1")
    return GateThresholds(
        cosine_threshold=cosine,
        anchor_threshold=anchor,
        min_supporting_chunks=min_chunks,
        calibration_dataset_sha256=str(payload["calibration_dataset_sha256"]),
        calibration_results_sha256=str(payload["calibration_results_sha256"]),
        schema_version=str(payload["schema_version"]),
        warning=str(payload.get("warning", "")),
    )
