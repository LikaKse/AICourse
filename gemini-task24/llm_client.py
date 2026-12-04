"""Deterministic offline LLM mocks. No network and no paid API clients."""

from __future__ import annotations

import json
import re
from typing import Callable, Protocol

import settings
from models import LLMRequest, LLMResponse
from relevance_gate import anchor_matches, extract_anchors, tokenize

CONTEXT_RE = re.compile(
    r"\[S(\d+)\]\n"
    r"source: (.*?)\n"
    r"section: (.*?)\n"
    r"lines: (.*?)\n\n"
    r"(.*?)(?=\n\n\[S\d+\]\n|\n\nВопрос:|\Z)",
    re.DOTALL,
)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


class LLMClient(Protocol):
    provider: str

    def generate(self, request: LLMRequest) -> LLMResponse: ...


def _json_answer(answer: str, abstained: bool, quotes: list[dict[str, str]]) -> str:
    return json.dumps(
        {"answer": answer, "abstained": abstained, "quotes": quotes},
        ensure_ascii=False,
    )


def abstention_payload() -> str:
    return _json_answer(settings.REFUSAL_TEMPLATE, True, [])


class FakeLLM:
    """Simple deterministic double for unit tests."""

    def __init__(
        self,
        responses: dict[str, str] | None = None,
        *,
        provider: str = "fake-test",
    ) -> None:
        self.responses = responses or {}
        self.provider = provider
        self.calls: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        question_id = str(request.metadata.get("question_id", ""))
        value = self.responses.get(question_id, abstention_payload())
        if isinstance(value, Exception):
            return LLMResponse(
                text="",
                model=request.model,
                provider=self.provider,
                error=f"{type(value).__name__}: {value}",
            )
        return LLMResponse(
            text=value,
            model=request.model,
            provider=self.provider,
            usage={"input_tokens": None, "output_tokens": None},
        )


class CallableFakeLLM:
    def __init__(self, fn: Callable[[LLMRequest], str], *, provider: str = "fake-callable") -> None:
        self.fn = fn
        self.provider = provider

    def generate(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(text=self.fn(request), model=request.model, provider=self.provider)


class ExtractiveFakeLLM:
    """Selects verbatim sentences from the retrieved context.

    This is intentionally not an answer generator with world knowledge. It only
    rearranges sentences that are already present in the context. If no sentence
    shares an anchor with the question, it abstains.
    """

    provider = settings.FAKE_PROVIDER

    def __init__(self, *, max_sentences: int = 3, max_chars: int = 700) -> None:
        self.max_sentences = max_sentences
        self.max_chars = max_chars
        self.calls: list[LLMRequest] = []

    @staticmethod
    def _question_from_prompt(prompt: str) -> str:
        marker = "Вопрос:\n"
        if marker not in prompt:
            return ""
        return prompt.split(marker, 1)[1].rsplit("\n\nОтвет:", 1)[0].strip()

    @staticmethod
    def _blocks(prompt: str) -> list[dict[str, str]]:
        blocks: list[dict[str, str]] = []
        for match in CONTEXT_RE.finditer(prompt):
            blocks.append(
                {
                    "label": f"S{match.group(1)}",
                    "source": match.group(2).strip(),
                    "section": match.group(3).strip(),
                    "lines": match.group(4).strip(),
                    "text": match.group(5),
                }
            )
        return blocks

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        question = self._question_from_prompt(request.user_prompt)
        anchors = [str(item["token"]) for item in extract_anchors(question)]
        blocks = self._blocks(request.user_prompt)
        candidates: list[dict[str, object]] = []
        for block_index, block in enumerate(blocks):
            chunk_tokens = set(tokenize(block["text"]))
            for position, sentence in enumerate(SENTENCE_SPLIT_RE.split(block["text"])):
                sentence = sentence.strip()
                if len(sentence) < 20:
                    continue
                score = sum(
                    1
                    for anchor in anchors
                    if any(anchor_matches(anchor, token) for token in chunk_tokens)
                )
                if score <= 0:
                    continue
                normalized_tokens = set(tokenize(sentence))
                local_score = sum(
                    1
                    for anchor in anchors
                    if any(anchor_matches(anchor, token) for token in normalized_tokens)
                )
                if local_score <= 0:
                    continue
                candidates.append(
                    {
                        "sentence": sentence,
                        "label": block["label"],
                        "score": local_score * 10 + score,
                        "block": block_index,
                        "position": position,
                    }
                )
        candidates.sort(
            key=lambda item: (
                -int(item["score"]),
                int(item["block"]),
                int(item["position"]),
            )
        )
        selected: list[dict[str, object]] = []
        seen: set[str] = set()
        total_chars = 0
        for candidate in candidates:
            sentence = str(candidate["sentence"])
            key = " ".join(sentence.casefold().split())
            if key in seen:
                continue
            if selected and total_chars + len(sentence) > self.max_chars:
                continue
            selected.append(candidate)
            seen.add(key)
            total_chars += len(sentence)
            if len(selected) >= self.max_sentences:
                break
        if not selected:
            return LLMResponse(
                text=abstention_payload(),
                model=request.model,
                provider=self.provider,
            )
        parts: list[str] = []
        quotes: list[dict[str, str]] = []
        for index, item in enumerate(selected, start=1):
            sentence = str(item["sentence"])
            label = str(item["label"])
            parts.append(f"{sentence} [{label}]")
            quotes.append({"text": sentence, "source_label": label})
        return LLMResponse(
            text=_json_answer(" ".join(parts), False, quotes),
            model=request.model,
            provider=self.provider,
            usage={"input_tokens": None, "output_tokens": None},
        )
