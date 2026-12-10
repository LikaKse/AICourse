from __future__ import annotations

import unittest

import settings
from prompts import RAG_POLICY
from token_accounting import (
    FakeTokenizer,
    build_budget,
    count_chatml,
    render_chatml,
)


class TokenAccountingTest(unittest.TestCase):
    def test_chatml_shape(self) -> None:
        text = render_chatml("system", "user")
        self.assertEqual(
            text,
            "<|im_start|>system\nsystem<|im_end|>\n"
            "<|im_start|>user\nuser<|im_end|>\n"
            "<|im_start|>assistant\n",
        )

    def test_fake_tokenizer_is_deterministic(self) -> None:
        tokenizer = FakeTokenizer()
        self.assertEqual(tokenizer.count("один два три"), 3)
        self.assertEqual(tokenizer.count("один два три"), 3)
        self.assertEqual(tokenizer.count(""), 0)

    def test_budget_separates_instruction_and_question(self) -> None:
        tokenizer = FakeTokenizer()
        budget = build_budget(
            tokenizer,
            system=settings.QWEN_SYSTEM_PROMPT,
            base_user_prompt="policy and question",
            instruction_text=RAG_POLICY,
            question_text="Что такое RAG?",
            context_size=2048,
            max_output_tokens=192,
            safety_margin=128,
        )
        self.assertGreater(budget.instruction_tokens, 0)
        self.assertGreater(budget.question_tokens, 0)
        self.assertGreater(budget.fixed_prompt_tokens, 0)
        self.assertGreater(budget.evidence_budget, 0)
        self.assertEqual(budget.output_reserve, 320)

    def test_tiny_context_has_negative_evidence_budget(self) -> None:
        budget = build_budget(
            FakeTokenizer(),
            system=settings.QWEN_SYSTEM_PROMPT,
            base_user_prompt="long base prompt",
            instruction_text=RAG_POLICY,
            question_text="question",
            context_size=10,
            max_output_tokens=20,
            safety_margin=10,
        )
        self.assertLess(budget.evidence_budget, 0)

    def test_count_chatml(self) -> None:
        tokenizer = FakeTokenizer()
        self.assertEqual(
            count_chatml(tokenizer, "s", "u"),
            tokenizer.count(render_chatml("s", "u")),
        )


if __name__ == "__main__":
    unittest.main()
