"""Query rewrite: deterministic FakeRewriter and guarded future GeminiRewriter."""

from __future__ import annotations

import os
import re
from typing import Protocol

import settings
from lexical_retrieval import extract_identifiers
from models import Question, RewriteResult


class Rewriter(Protocol):
    def rewrite(self, question: Question) -> RewriteResult: ...


STOPWORDS = {
    "что", "как", "какие", "какой", "какая", "где", "почему", "при", "в", "на",
    "по", "и", "с", "для", "это", "the", "what", "is", "are", "a", "an", "of",
}


class FakeRewriter:
    provider = "fake"

    def rewrite(self, question: Question) -> RewriteResult:
        source = question.question.strip()
        identifiers = extract_identifiers(source)
        words = [
            word.strip(".,:;!?()[]{}")
            for word in re.findall(r"[A-Za-zА-Яа-яЁё0-9_.-]+", source)
        ]
        words = [word for word in words if word.casefold() not in STOPWORDS and word]
        rules: list[str] = []
        rewritten = " ".join(words)

        profile = re.search(r"(?i)профил\w*\s+([A-Z])", source)
        if profile and "настрой" in source.casefold():
            rewritten = f"Профиль {profile.group(1)} настройки"
            rules.append("profile_settings")

        if "demo" in source.casefold() and "показы" in source.casefold():
            rewritten = "demo наблюдения отчёты"
            rules.append("demo_observation_report")

        if "что возвращает" in source.casefold():
            rewritten = " ".join(identifiers + ["возвращает"])
            rules.append("return_identifiers")

        for identifier in identifiers:
            if identifier.casefold() not in rewritten.casefold():
                rewritten += " " + identifier
        rules.append("identifier_preservation")
        rewritten = " ".join(rewritten.split())
        return RewriteResult(
            original=source,
            rewritten=rewritten or source,
            provider=self.provider,
            rules=tuple(dict.fromkeys(rules)),
            model="fake-rules",
        )


class GeminiRewriter:
    provider = "gemini"

    def __init__(self, *, allow_live: bool, api_key: str | None = None) -> None:
        if not allow_live:
            raise RuntimeError("GeminiRewriter требует --allow-live")
        if not (api_key or os.environ.get("GEMINI_API_KEY")):
            raise RuntimeError("GEMINI_API_KEY не задан")
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError("google-genai не установлен") from exc
        self._genai = genai
        self._types = types
        self._client = genai.Client(api_key=api_key or os.environ.get("GEMINI_API_KEY"))
        self.used = 0

    def rewrite(self, question: Question) -> RewriteResult:
        self.used += 1
        prompt = (
            "Перепиши вопрос в короткий поисковый запрос для поиска по технической "
            "базе знаний. Сохрани точные имена функций, классов, error-кодов, версий "
            "и идентификаторов. Не отвечай на вопрос, верни только запрос.\n\n"
            f"Вопрос: {question.question}"
        )
        try:
            response = self._client.models.generate_content(
                model=settings.LLM_MODEL,
                contents=prompt,
                config=self._types.GenerateContentConfig(
                    temperature=settings.LLM_TEMPERATURE,
                    max_output_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
                ),
            )
            text = (getattr(response, "text", "") or "").strip()
            return RewriteResult(
                original=question.question,
                rewritten=text or question.question,
                provider=self.provider,
                rules=("gemini_rewrite",),
                model=settings.LLM_MODEL,
            )
        except Exception as exc:  # pragma: no cover - live only
            return RewriteResult(
                original=question.question,
                rewritten=question.question,
                provider=self.provider,
                rules=("gemini_rewrite_failed",),
                model=settings.LLM_MODEL,
                error=f"{type(exc).__name__}: {exc}",
            )
