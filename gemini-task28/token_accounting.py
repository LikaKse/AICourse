"""ChatML renderer и интерфейс подсчёта токенов.

M1 использует только FakeTokenizer. Реальный llama-tokenize запрещён до M2.
"""

from __future__ import annotations

import re
from typing import Protocol

from models import TokenBudget


class Tokenizer(Protocol):
    """Интерфейс подсчёта токенов."""

    def count(self, text: str) -> int: ...


class FakeTokenizer:
    """Детерминированный offline-токенизатор для M1.

    Считает whitespace-separated фрагменты. Это не токенизатор Qwen и не
    претендует на точность; в M2 его заменит llama-tokenize.
    """

    def __init__(self) -> None:
        self.calls = 0

    def count(self, text: str) -> int:
        self.calls += 1
        return len(re.findall(r"\S+", text))


def render_chatml(system: str, user: str) -> str:
    """Рендерит Qwen2.5 ChatML ровно в форме, проверенной в Day26."""

    return (
        "<|im_start|>system\n"
        + system
        + "<|im_end|>\n"
        + "<|im_start|>user\n"
        + user
        + "<|im_end|>\n"
        + "<|im_start|>assistant\n"
    )


def count_chatml(tokenizer: Tokenizer, system: str, user: str) -> int:
    return tokenizer.count(render_chatml(system, user))


def build_budget(
    tokenizer: Tokenizer,
    *,
    system: str,
    base_user_prompt: str,
    instruction_text: str,
    question_text: str,
    context_size: int,
    max_output_tokens: int,
    safety_margin: int,
) -> TokenBudget:
    """Считает бюджет с отдельными долями instruction/question/evidence."""

    if context_size <= 0:
        raise ValueError("context_size должен быть > 0")
    if max_output_tokens <= 0:
        raise ValueError("max_output_tokens должен быть > 0")
    if safety_margin < 0:
        raise ValueError("safety_margin должен быть >= 0")
    instruction_tokens = tokenizer.count(instruction_text)
    question_tokens = tokenizer.count(question_text)
    fixed_prompt_tokens = count_chatml(tokenizer, system, base_user_prompt)
    output_reserve = max_output_tokens + safety_margin
    evidence_budget = context_size - output_reserve - fixed_prompt_tokens
    return TokenBudget(
        context_size=context_size,
        max_output_tokens=max_output_tokens,
        safety_margin=safety_margin,
        instruction_tokens=instruction_tokens,
        question_tokens=question_tokens,
        fixed_prompt_tokens=fixed_prompt_tokens,
        evidence_budget=evidence_budget,
        output_reserve=output_reserve,
    )
