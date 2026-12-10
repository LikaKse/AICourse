"""Context manager с бюджетом токенов и целыми чанками.

В M1 чанки никогда не обрезаются посередине: если следующий чанк не влезает,
он и все последующие по рангу отбрасываются. Если не влезает даже top1,
выставляется context_overflow.
"""

from __future__ import annotations

import settings
from models import ContextItem, ContextSelection, Question, RetrievedChunk
from prompts import RAG_POLICY, build_user_prompt
from token_accounting import (
    FakeTokenizer,
    Tokenizer,
    build_budget,
    render_chatml,
)


class ContextManager:
    def __init__(
        self,
        tokenizer: Tokenizer | None = None,
        *,
        system_prompt: str = settings.QWEN_SYSTEM_PROMPT,
        context_size: int = settings.DEFAULT_CONTEXT_SIZE,
        max_output_tokens: int = settings.DEFAULT_MAX_OUTPUT_TOKENS,
        safety_margin: int = settings.DEFAULT_SAFETY_MARGIN,
    ) -> None:
        if context_size not in settings.ALLOWED_CONTEXT_SIZES:
            raise ValueError(
                f"context_size должен быть одним из {settings.ALLOWED_CONTEXT_SIZES}"
            )
        if not 1 <= max_output_tokens <= settings.MAX_OUTPUT_TOKENS:
            raise ValueError(
                f"max_output_tokens должен быть 1..{settings.MAX_OUTPUT_TOKENS}"
            )
        if safety_margin < 0:
            raise ValueError("safety_margin должен быть >= 0")
        self.tokenizer = tokenizer or FakeTokenizer()
        self.system_prompt = system_prompt
        self.context_size = context_size
        self.max_output_tokens = max_output_tokens
        self.safety_margin = safety_margin

    def select(
        self,
        question: Question | str,
        retrieved: list[RetrievedChunk] | tuple[RetrievedChunk, ...],
        *,
        top_k: int = settings.DEFAULT_TOP_K,
    ) -> ContextSelection:
        if top_k < 1:
            raise ValueError("top_k должен быть >= 1")
        question_text = question.question if isinstance(question, Question) else str(question)
        candidates = list(retrieved)[:top_k]
        base_prompt = build_user_prompt(question_text, [])
        budget = build_budget(
            self.tokenizer,
            system=self.system_prompt,
            base_user_prompt=base_prompt,
            instruction_text=RAG_POLICY,
            question_text=question_text,
            context_size=self.context_size,
            max_output_tokens=self.max_output_tokens,
            safety_margin=self.safety_margin,
        )

        included: list[ContextItem] = []
        blocks: list[ContextItem] = []
        dropped: list[RetrievedChunk] = []
        for index, candidate in enumerate(candidates):
            label = f"S{len(included) + 1}"
            item = ContextItem(
                label=label,
                rank=candidate.rank,
                score=candidate.score,
                chunk=candidate.chunk,
            )
            trial = blocks + [item]
            prompt = build_user_prompt(question_text, trial)
            tokens = self.tokenizer.count(render_chatml(self.system_prompt, prompt))
            if tokens + budget.output_reserve <= self.context_size:
                included.append(item)
                blocks.append(item)
            else:
                dropped = candidates[index:]
                break

        prompt = build_user_prompt(question_text, included)
        chatml = render_chatml(self.system_prompt, prompt)
        prompt_tokens = self.tokenizer.count(chatml)
        evidence_tokens = max(0, prompt_tokens - budget.fixed_prompt_tokens)
        return ContextSelection(
            question=question_text,
            requested_top_k=top_k,
            included=tuple(included),
            dropped=tuple(dropped),
            user_prompt=prompt,
            chatml_prompt=chatml,
            prompt_tokens=prompt_tokens,
            evidence_tokens=evidence_tokens,
            budget=budget,
            context_overflow=bool(candidates) and not included,
            truncated=bool(dropped),
        )
