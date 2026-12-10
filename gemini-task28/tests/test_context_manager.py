from __future__ import annotations

import unittest

from context_manager import ContextManager
from tests.helpers import make_chunk, make_retrieved


def chunks(count: int, words: int = 10):
    result = []
    for index in range(count):
        text = " ".join(f"слово{index}_{word}" for word in range(words))
        result.append(
            make_retrieved(
                make_chunk(
                    f"chunk-{index}",
                    text=text,
                    ordinal=index,
                ),
                rank=index + 1,
                score=0.9 - index * 0.01,
            )
        )
    return result


class ContextManagerTest(unittest.TestCase):
    def manager(self, **kwargs) -> ContextManager:
        params = dict(context_size=1024, max_output_tokens=192, safety_margin=128)
        params.update(kwargs)
        return ContextManager(**params)

    def test_top1_includes_one_chunk(self) -> None:
        selected = self.manager().select("вопрос", chunks(5), top_k=1)
        self.assertEqual(len(selected.included), 1)
        self.assertEqual(selected.included[0].label, "S1")
        self.assertFalse(selected.truncated)

    def test_top3_includes_three_chunks(self) -> None:
        selected = self.manager().select("вопрос", chunks(5), top_k=3)
        self.assertEqual([item.label for item in selected.included], ["S1", "S2", "S3"])
        self.assertEqual(len(selected.dropped), 0)

    def test_top5_includes_five_small_chunks(self) -> None:
        selected = self.manager().select("вопрос", chunks(5), top_k=5)
        self.assertEqual(len(selected.included), 5)
        self.assertEqual([item.label for item in selected.included], ["S1", "S2", "S3", "S4", "S5"])

    def test_budget_drops_chunks_and_keeps_whole_text(self) -> None:
        retrieved = chunks(5, words=250)
        selected = self.manager().select("вопрос", retrieved, top_k=5)
        self.assertTrue(selected.truncated)
        self.assertGreater(len(selected.dropped), 0)
        self.assertLess(len(selected.included), 5)
        for item in selected.included:
            self.assertIn(item.chunk.text, selected.user_prompt)

    def test_top1_overflow(self) -> None:
        retrieved = chunks(1, words=2000)
        selected = self.manager().select("вопрос", retrieved, top_k=1)
        self.assertTrue(selected.context_overflow)
        self.assertEqual(len(selected.included), 0)
        self.assertEqual(len(selected.dropped), 1)

    def test_dropped_chunks_are_recorded(self) -> None:
        retrieved = chunks(5, words=250)
        selected = self.manager().select("вопрос", retrieved, top_k=5)
        self.assertEqual(
            [item.chunk.chunk_id for item in selected.dropped],
            [item.chunk.chunk_id for item in retrieved[len(selected.included):]],
        )

    def test_labels_only_for_included_chunks(self) -> None:
        retrieved = chunks(5, words=250)
        selected = self.manager().select("вопрос", retrieved, top_k=5)
        labels = [item.label for item in selected.included]
        self.assertEqual(labels, [f"S{index}" for index in range(1, len(labels) + 1)])
        for item in selected.dropped:
            self.assertNotIn(f"S{retrieved.index(item) + 1}", labels)

    def test_budget_breakdown_is_present(self) -> None:
        selected = self.manager().select("вопрос", chunks(2), top_k=2)
        self.assertGreater(selected.budget.instruction_tokens, 0)
        self.assertGreater(selected.budget.question_tokens, 0)
        self.assertGreater(selected.budget.output_reserve, 0)
        self.assertGreater(selected.prompt_tokens, selected.budget.fixed_prompt_tokens)

    def test_invalid_context_size_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ContextManager(context_size=777)


if __name__ == "__main__":
    unittest.main()
