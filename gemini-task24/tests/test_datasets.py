import hashlib
import json
import unittest

import settings
from scripts.audit_calibration import load_calibration


class DatasetsTest(unittest.TestCase):
    def test_control_is_byte_copy_of_day22(self):
        source = settings.TASK22_ROOT / "dataset.json"
        self.assertTrue(source.is_file())
        self.assertEqual(
            hashlib.sha256(source.read_bytes()).hexdigest(),
            hashlib.sha256(settings.CONTROL_DATASET.read_bytes()).hexdigest(),
        )
        payload = json.loads(settings.CONTROL_DATASET.read_text(encoding="utf-8"))
        self.assertEqual(len(payload["questions"]), 10)

    def test_traps_are_five_and_separate(self):
        payload = json.loads(settings.TRAP_DATASET.read_text(encoding="utf-8"))
        self.assertEqual(len(payload["questions"]), 5)
        trap_ids = {item["id"] for item in payload["questions"]}
        control = json.loads(settings.CONTROL_DATASET.read_text(encoding="utf-8"))
        control_ids = {item["id"] for item in control["questions"]}
        self.assertFalse(trap_ids & control_ids)
        for item in payload["questions"]:
            self.assertTrue(item["absence_patterns"])
            self.assertTrue(item["why_unanswerable"])
            self.assertTrue(item["correct_refusal"])
            self.assertTrue(item["expected_abstained"])

    def test_calibration_has_16(self):
        questions = load_calibration(settings.CALIBRATION_DATASET)
        self.assertEqual(len(questions), 16)
        self.assertEqual(
            sum(1 for item in questions if item.label == "answerable"), 8
        )
        self.assertEqual(
            sum(1 for item in questions if item.label == "unanswerable"), 8
        )

    @unittest.skipUnless(settings.TRAP_AUDIT.is_file(), "trap audit not built")
    def test_trap_audit_matches_db_index(self):
        audit = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
        self.assertTrue(audit["all_valid"])
        self.assertEqual(audit["chunk_count"], 249)
        self.assertEqual(audit["document_count"], 10)
        self.assertEqual(len(audit["documents"]), 10)

    def test_requirements_have_no_paid_api(self):
        text = (settings.PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("google-genai", text)


if __name__ == "__main__":
    unittest.main()
