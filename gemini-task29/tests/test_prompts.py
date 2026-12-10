from __future__ import annotations

import json
import unittest

import config
import experiment
import prompts


class PromptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        questions = experiment.load_control_questions()
        evidence = experiment.load_evidence()
        cls.question = questions[0]["question"]
        cls.evidence = evidence[questions[0]["id"]]["evidence"]

    def test_chatml_render(self) -> None:
        rendered = prompts.render_chatml("SYS", "USER")
        self.assertEqual(
            rendered,
            "<|im_start|>system\nSYS<|im_end|>\n"
            "<|im_start|>user\nUSER<|im_end|>\n"
            "<|im_start|>assistant\n",
        )

    def test_p1_p2_share_user_and_evidence(self) -> None:
        p1 = prompts.build_prompt("P1", self.question, self.evidence)
        p2 = prompts.build_prompt("P2", self.question, self.evidence)
        user1 = prompts.build_user_prompt(self.question, self.evidence)
        user2 = prompts.build_user_prompt(self.question, self.evidence)
        self.assertEqual(user1, user2)
        self.assertIn(user1, p1)
        self.assertIn(user1, p2)
        self.assertNotEqual(p1, p2)
        self.assertIn("[S1]", p1)
        self.assertIn("[S5]", p1)

    def test_evidence_labels(self) -> None:
        labels = [item.label for item in self.evidence]
        self.assertEqual(labels, ["S1", "S2", "S3", "S4", "S5"])
        for item in self.evidence:
            self.assertTrue(item.text)
            self.assertTrue(item.source)

    def test_no_evaluation_fields_in_prompts(self) -> None:
        for prompt_id in config.PROMPT_IDS:
            prompt = prompts.build_prompt(prompt_id, self.question, self.evidence)
            for marker in (
                "expected_answer",
                "expected_source",
                "expected_section",
                "required_facts",
                "manual_review_if",
                "evidence_groups",
            ):
                self.assertNotIn(marker, prompt)
            q01 = json.loads(config.DAY22_DATASET.read_text(encoding="utf-8"))["questions"][0]
            self.assertNotIn(q01["expected_answer"], prompt)
            self.assertEqual(prompt.count("<|im_start|>"), 3)
            self.assertEqual(prompt.count("<|im_end|>"), 2)

    def test_unknown_prompt_id(self) -> None:
        with self.assertRaises(ValueError):
            prompts.build_prompt("P3", self.question, self.evidence)

    def test_prompt_sha_is_stable(self) -> None:
        p1 = prompts.build_prompt("P1", self.question, self.evidence)
        p2 = prompts.build_prompt("P1", self.question, self.evidence)
        self.assertEqual(prompts.prompt_sha256(p1), prompts.prompt_sha256(p2))


if __name__ == "__main__":
    unittest.main()
