"""Deterministic quality evaluation for Day29 answers.

Legacy substring metrics are kept for compatibility.  The M4.6 rubric adds
boundary-aware phrases, regex conditions, separate coverage/correctness fields,
citation checks and truncation diagnostics.  Execution validity is deliberately
separate from answer quality: ``completed_valid`` does not mean ``correct``.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

WHITESPACE = re.compile(r"\s+")

EVIDENCE_COPY_NGRAM_CHARS = 24
EVIDENCE_COPY_MIN_MATCHED_CHARS = 40
EVIDENCE_COPY_THRESHOLD = 0.5

EVAL_VERSION = "day29-m4.6-v1"
RUBRIC_PATH = Path(__file__).with_name("eval_rubric.json")


def load_rubric(path: Path = RUBRIC_PATH) -> dict:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if "eval_version" not in payload or "questions" not in payload:
        raise ValueError("invalid eval rubric")
    return payload


def rubric_sha256(path: Path = RUBRIC_PATH) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def local_question(question_id: str, default: str) -> str:
    """Day29-local question override; never mutates Day22 dataset."""

    question = (DEFAULT_RUBRIC.get("questions") or {}).get(question_id) or {}
    return str(question.get("question") or default)


DEFAULT_RUBRIC = load_rubric()

ABSTAIN_PATTERNS = (
    "не знаю",
    "нельзя ответить",
    "ответить нельзя",
    "не могу ответить",
    "недостаточно информации",
    "недостаточно данных",
    "нет информации",
    "не содержится",
    "не указано",
    "abstain",
    "i don't know",
    "i do not know",
    "cannot answer",
    "can't answer",
    "not enough information",
)

CITATION_RE = re.compile(r"\[S[1-5]\]", re.IGNORECASE)


def normalize(text: str) -> str:
    return WHITESPACE.sub(" ", (text or "").strip().casefold())


def detect_abstention(answer: str) -> bool:
    text = normalize(answer)
    if not text:
        return True
    return any(pattern in text for pattern in ABSTAIN_PATTERNS)


def _phrase_present(text: str, phrase: str) -> bool:
    """Boundary-aware phrase match (avoids ``формальный`` in ``неформальный``)."""

    phrase = normalize(phrase)
    if not phrase:
        return False
    left = r"(?<![\w])" if re.match(r"^\w", phrase, re.UNICODE) else ""
    right = r"(?![\w])" if re.search(r"\w$", phrase, re.UNICODE) else ""
    return re.search(left + re.escape(phrase) + right, text, re.UNICODE) is not None


def _regex_match(text: str, pattern: str) -> bool:
    try:
        return re.search(pattern, text, re.IGNORECASE | re.UNICODE) is not None
    except re.error:
        return False


def match_fact(normalized_answer: str, fact: dict) -> bool:
    """Match one rubric fact.

    Supported keys: ``all_of`` / ``any_of`` (boundary-aware phrases) and
    ``regex_all`` / ``regex_any`` (regular expressions).
    """

    all_of = tuple(normalize(item) for item in fact.get("all_of", ()))
    any_of = tuple(normalize(item) for item in fact.get("any_of", ()))
    regex_all = tuple(fact.get("regex_all", ()))
    regex_any = tuple(fact.get("regex_any", ()))

    if all_of and not all(_phrase_present(normalized_answer, item) for item in all_of):
        return False
    if any_of and not any(_phrase_present(normalized_answer, item) for item in any_of):
        return False
    if regex_all and not all(_regex_match(normalized_answer, item) for item in regex_all):
        return False
    if regex_any and not any(_regex_match(normalized_answer, item) for item in regex_any):
        return False
    return bool(all_of or any_of or regex_all or regex_any)


def _longest_true_run(flags: list[bool]) -> int:
    longest = 0
    current = 0
    for flag in flags:
        if flag:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def evidence_copy_metrics(
    answer: str,
    evidence_texts: list[str] | tuple[str, ...],
) -> dict:
    """Measure verbatim reuse of evidence; diagnostic only."""

    answer_norm = normalize(answer)
    evidence_norm = " ".join(normalize(text) for text in evidence_texts if text)
    if not answer_norm:
        return {
            "evidence_copy_suspected": False,
            "evidence_copy_coverage": 0.0,
            "evidence_copy_covered_chars": 0,
            "evidence_copy_longest_chars": 0,
        }

    covered = [False] * len(answer_norm)
    gram = min(EVIDENCE_COPY_NGRAM_CHARS, len(answer_norm))
    if gram and answer_norm in evidence_norm:
        covered = [True] * len(answer_norm)
    elif gram:
        for start in range(len(answer_norm) - gram + 1):
            if answer_norm[start : start + gram] in evidence_norm:
                for index in range(start, start + gram):
                    covered[index] = True

    matched = sum(covered)
    coverage = matched / len(answer_norm)
    suspected = (
        coverage >= EVIDENCE_COPY_THRESHOLD
        and matched >= EVIDENCE_COPY_MIN_MATCHED_CHARS
        and len(answer_norm) >= EVIDENCE_COPY_MIN_MATCHED_CHARS
    )
    return {
        "evidence_copy_suspected": suspected,
        "evidence_copy_coverage": round(coverage, 4),
        "evidence_copy_covered_chars": matched,
        "evidence_copy_longest_chars": _longest_true_run(covered),
    }


def _coverage(covered: list[str], facts: list[dict]) -> float:
    return round(len(covered) / len(facts), 4) if facts else 1.0


def evaluate_answer(
    answer: str,
    *,
    required_facts: list[dict] | tuple[dict, ...] | None = None,
    forbidden: list[str] | tuple[str, ...] | None = None,
    manual_review_if: list[str] | tuple[str, ...] = (),
    expected_abstained: bool | None = None,
    evidence_texts: list[str] | tuple[str, ...] = (),
    rubric: dict | None = None,
    question_id: str | None = None,
    execution_validity: bool | None = None,
    stop_reason: str | None = None,
    completion_tokens: int | None = None,
    prompt_id: str | None = None,
) -> dict:
    rubric_question = None
    if rubric is not None and question_id is not None:
        rubric_question = (rubric.get("questions") or {}).get(question_id)

    if rubric_question is not None:
        facts = list(rubric_question.get("required_facts", ()))
        additional = list(rubric_question.get("additional_facts", ()))
        forbidden_items = list(rubric_question.get("forbidden", ()))
        expected_abstained = bool(rubric_question.get("expected_abstained", False))
        citations_required = bool(rubric_question.get("citations_required", False))
        rubric_version = str((rubric or {}).get("eval_version", EVAL_VERSION))
    else:
        facts = list(required_facts or ())
        additional = []
        forbidden_items = list(forbidden or ())
        if expected_abstained is None:
            expected_abstained = False
        citations_required = False
        rubric_version = EVAL_VERSION if rubric is None else str(
            (rubric or {}).get("eval_version", EVAL_VERSION)
        )

    normalized = normalize(answer)
    covered = [fact["id"] for fact in facts if match_fact(normalized, fact)]
    missing = [fact["id"] for fact in facts if fact["id"] not in covered]
    additional_covered = [
        fact["id"] for fact in additional if match_fact(normalized, fact)
    ]
    additional_missing = [
        fact["id"] for fact in additional if fact["id"] not in additional_covered
    ]
    forbidden_hits = [
        claim
        for claim in forbidden_items
        if normalize(claim) and _phrase_present(normalized, claim)
    ]
    manual_flags = [
        pattern
        for pattern in manual_review_if
        if normalize(pattern) and _phrase_present(normalized, pattern)
    ]
    abstained = detect_abstention(answer)

    evidence_norm = " ".join(normalize(text) for text in evidence_texts if text)
    evidence_required_missing = [
        fact["id"]
        for fact in facts
        if evidence_norm and not match_fact(evidence_norm, fact)
    ]
    evidence_support = (
        None
        if not evidence_texts
        else (not evidence_required_missing)
    )

    effective_expected_abstained = bool(expected_abstained)
    if evidence_texts and evidence_required_missing:
        # If the supplied context cannot support the required facts, a refusal
        # is the correct behaviour; an externally grounded answer is not.
        effective_expected_abstained = True

    all_facts = bool(facts) and not missing
    abstention_correct = abstained == effective_expected_abstained
    if effective_expected_abstained:
        factual_correctness = abstained and not forbidden_hits
    else:
        factual_correctness = all_facts and not forbidden_hits and not abstained
    legacy_is_correct = all_facts and not forbidden_hits and not abstained

    copy = evidence_copy_metrics(answer, evidence_texts)
    citations = sorted(set(match.upper() for match in CITATION_RE.findall(answer)))
    citation_compliance = None
    if rubric_question is not None:
        citation_compliance = (not citations_required) or bool(citations)

    truncated = normalize(stop_reason or "") == "max_tokens"
    if not truncated and answer.rstrip().endswith("**"):
        truncated = True

    review_reasons: list[str] = []
    if manual_flags:
        review_reasons.append("manual_review_if")
    if copy["evidence_copy_suspected"]:
        review_reasons.append("evidence_copy_suspected")
    if truncated:
        review_reasons.append("truncated")
    if missing:
        review_reasons.append("required_facts_missing")
    if additional_missing:
        review_reasons.append("additional_facts_missing")
    if citation_compliance is False:
        review_reasons.append("citation_missing")
    if abstained and not effective_expected_abstained:
        review_reasons.append("unexpected_abstention")
    if effective_expected_abstained and not abstained:
        review_reasons.append("expected_abstention_missing")
    if evidence_texts and evidence_required_missing:
        review_reasons.append("evidence_insufficient")

    # Citation-only / evidence-fragment output: labels or source headers but no
    # complete set of required facts.
    citation_only = bool(
        missing and (citations or re.search(r"\[source:", normalized))
    )
    if citation_only:
        review_reasons.append("citation_only_or_fragment")

    citation_ok = (not citations_required) or citation_compliance is True
    if effective_expected_abstained:
        quality_usable = (
            execution_validity is True
            and abstention_correct
            and not forbidden_hits
        )
    else:
        quality_usable = (
            execution_validity is True
            and factual_correctness
            and _coverage(covered, facts) == 1.0
            and evidence_support is True
            and not copy["evidence_copy_suspected"]
            and not truncated
            and citation_ok
            and not citation_only
            and not abstained
        )
    quality_complete = quality_usable and _coverage(additional_covered, additional) == 1.0

    if evidence_texts and evidence_required_missing:
        grounding = "insufficient_evidence"
    elif evidence_texts and citations_required and not citations:
        grounding = "unverified_no_citations"
    elif evidence_texts:
        grounding = "supported_by_required_terms"
    else:
        grounding = "not_evaluated"

    return {
        "eval_version": rubric_version,
        "question_id": question_id,
        "prompt_id": prompt_id,
        "execution_validity": execution_validity,
        # legacy fields
        "required_facts_total": len(facts),
        "required_facts_covered": covered,
        "required_facts_missing": missing,
        "forbidden_claims": forbidden_hits,
        "manual_review_flags": manual_flags,
        "abstained": abstained,
        "abstention_correct": abstention_correct,
        "is_correct": legacy_is_correct,
        **copy,
        # new M4.6 metrics
        "required_facts_coverage": _coverage(covered, facts),
        "additional_facts_total": len(additional),
        "additional_facts_covered": additional_covered,
        "additional_facts_missing": additional_missing,
        "additional_coverage": _coverage(additional_covered, additional),
        "completeness": _coverage(additional_covered, additional),
        "factual_correctness": factual_correctness,
        "quality_usable": quality_usable,
        "quality_complete": quality_complete,
        "evidence_grounding": grounding,
        "evidence_support": evidence_support,
        "evidence_required_missing": evidence_required_missing,
        "truncation": truncated,
        "citation_only_or_fragment": citation_only,
        "citations": citations,
        "citations_required": citations_required,
        "citation_compliance": citation_compliance,
        "expected_abstained": effective_expected_abstained,
        "needs_manual_review": bool(review_reasons),
        "manual_review_reasons": review_reasons,
    }
