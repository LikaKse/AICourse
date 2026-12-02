import json
import unittest
from pathlib import Path

import settings
from experiment import load_questions

TASK21_MANIFEST = settings.TASK21_ROOT / "corpus" / "manifest.json"


class DatasetTest(unittest.TestCase):
    def test_main_ten_and_extra_q11(self):
        main = load_questions(settings.DATASET_PATH)
        extra = load_questions(settings.DATASET_EXTRA_PATH)
        self.assertEqual(len(main), 10)
        self.assertEqual(len(extra), 1)
        self.assertEqual(extra[0].id, "q11_filesystem_version")
        self.assertNotIn("q11_filesystem_version", {q.id for q in main})

    def test_sources_exist(self):
        origins = {item["origin"] for item in json.loads(TASK21_MANIFEST.read_text(encoding="utf-8"))["documents"]}
        for question in load_questions(settings.DATASET_PATH) + load_questions(settings.DATASET_EXTRA_PATH):
            self.assertIn(question.expected_source, origins, question.id)


if __name__ == "__main__":
    unittest.main()
