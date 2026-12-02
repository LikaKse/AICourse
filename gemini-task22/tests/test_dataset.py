import json
import unittest
from pathlib import Path

import settings
from experiment import load_dataset

TASK21_MANIFEST = settings.TASK21_ROOT / "corpus" / "manifest.json"


class DatasetTest(unittest.TestCase):
    def test_ten_index_questions(self):
        questions = load_dataset()
        self.assertEqual(len(questions), 10)
        self.assertEqual(len({q.id for q in questions}), 10)
        for question in questions:
            self.assertEqual(question.retrieval_scope, "index")
            self.assertTrue(question.expected_source)
            self.assertTrue(question.expected_section)
            self.assertTrue(question.evidence_groups)
            self.assertTrue(question.required_facts)
        self.assertEqual(questions[-1].id, "q10_model_payload")

    def test_sources_exist_in_day21_manifest(self):
        payload = json.loads(TASK21_MANIFEST.read_text(encoding="utf-8"))
        origins = {item["origin"] for item in payload["documents"]}
        for question in load_dataset():
            self.assertIn(question.expected_source, origins, question.id)


if __name__ == "__main__":
    unittest.main()
