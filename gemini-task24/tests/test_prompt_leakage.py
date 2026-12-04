import unittest

import settings
from experiment import load_control, load_traps
from prompts import build_request
from scripts.audit_calibration import load_calibration
from tests.fakes import evidence

TEXT = "Публичные имена catalog__search и notes__search. Ответ на вопрос."


class PromptLeakageTest(unittest.TestCase):
    def test_control_eval_fields_not_in_prompt(self):
        question = load_control()[0]
        request = build_request(
            question_id=question.id,
            question=question.question,
            evidence=[evidence(TEXT)],
        )
        prompt = request.system_instruction + "\n" + request.user_prompt
        self.assertNotIn(question.expected_answer, prompt)
        self.assertNotIn(question.expected_source, prompt)
        self.assertNotIn(question.expected_section, prompt)
        self.assertNotIn("required_facts", prompt)
        self.assertNotIn("evidence_groups", prompt)
        self.assertNotIn("forbidden", prompt)
        self.assertNotIn("chunk_id:", prompt)
        self.assertNotIn("chk_", prompt)

    def test_trap_metadata_not_in_prompt(self):
        trap = load_traps()[0]
        request = build_request(
            question_id=trap.id,
            question=trap.question,
            evidence=[evidence(TEXT)],
        )
        prompt = request.system_instruction + "\n" + request.user_prompt
        self.assertNotIn(trap.why_unanswerable, prompt)
        self.assertNotIn(trap.correct_refusal, prompt)
        for item in trap.similar_evidence:
            if len(item) > 20:
                self.assertNotIn(item, prompt)
        for item in trap.forbidden_claims:
            self.assertNotIn(item, prompt)

    def test_calibration_metadata_not_in_prompt(self):
        question = load_calibration()[0]
        request = build_request(
            question_id=question.id,
            question=question.question,
            evidence=[evidence(TEXT)],
        )
        prompt = request.system_instruction + "\n" + request.user_prompt
        self.assertNotIn(question.rationale, prompt)
        self.assertNotIn(question.origin, prompt)


if __name__ == "__main__":
    unittest.main()
