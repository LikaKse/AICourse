import json
import tempfile
import unittest
from pathlib import Path

from corpus_audit import (
    STATUS_BLOCKED,
    STATUS_CLEAN,
    STATUS_REVIEW,
    audit_file,
    audit_text,
    mask_value,
    write_report,
)

ROOT = Path(__file__).resolve().parent.parent


class AuditTest(unittest.TestCase):
    def test_clean_placeholder(self):
        result = audit_text("x", "GEMINI_API_KEY=...\nобычный текст\n")
        self.assertEqual(result.status, STATUS_CLEAN)

    def test_email_requires_review(self):
        result = audit_text("x", "contact: user@example.com")
        self.assertEqual(result.status, STATUS_REVIEW)
        self.assertTrue(any(item.type == "email" for item in result.findings))

    def test_api_key_blocked_and_masked(self):
        key = "AIza" + "A" * 35
        result = audit_text("x", f"key={key}")
        self.assertEqual(result.status, STATUS_BLOCKED)
        self.assertNotIn(key, json.dumps(result.to_dict(), ensure_ascii=False))
        self.assertIn("AIz***", result.findings[0].masked_fragment)

    def test_private_key_blocked(self):
        text = "-----BEGIN PRIVATE KEY-----\n" + "A" * 40 + "\n-----END PRIVATE KEY-----"
        result = audit_text("x", text)
        self.assertEqual(result.status, STATUS_BLOCKED)

    def test_report_json_has_no_raw_secret(self):
        key = "sk-" + "x" * 30
        result = audit_text("x", f"token={key}")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.json"
            write_report(path, [result.to_dict()])
            payload = path.read_text(encoding="utf-8")
            self.assertNotIn(key, payload)

    def test_personalization_report_is_clean(self):
        result = audit_file(ROOT.parent, "gemini-task12/results/personalization/report.md")
        self.assertEqual(result.status, STATUS_CLEAN)

    def test_mask_value(self):
        self.assertNotEqual(mask_value("user@example.com"), "user@example.com")
        self.assertIn("***", mask_value("user@example.com"))


if __name__ == "__main__":
    unittest.main()
