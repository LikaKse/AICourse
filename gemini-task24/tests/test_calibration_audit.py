import json
import unittest
from pathlib import Path

import settings
from models import ActiveIndex, CalibrationQuestion, SourceChunk
from scripts.audit_calibration import audit_calibration


def make_chunk(chunk_id, text, source="doc.md"):
    return SourceChunk(
        chunk_id=chunk_id,
        document_id="doc",
        source=source,
        title="T",
        section="S",
        section_path=("S",),
        text=text,
        char_start=0,
        char_end=len(text),
        line_start=1,
        line_end=1,
        token_count=len(text.split()),
    )


class FakeReader:
    db_path = Path("fake.db")

    def __init__(self, chunks):
        self.chunks = chunks

    def load_family(self, family):
        return (
            ActiveIndex(
                index_id="idx",
                family=family,
                build_fingerprint="f",
                status="ready",
                chunk_count=len(self.chunks),
                document_count=len({c.source for c in self.chunks}),
            ),
            self.chunks,
            None,
        )

    def document_coverage(self, index_id):
        result = {}
        for chunk in self.chunks:
            result[chunk.source] = result.get(chunk.source, 0) + 1
        return result

    def sha256(self):
        return "fake-sha"


class CalibrationAuditTest(unittest.TestCase):
    def test_positive_requires_supporting_chunk(self):
        question = CalibrationQuestion(
            id="p",
            question="q",
            label="answerable",
            expected_behavior="gate_pass",
            rationale="r",
            origin="o",
            supporting_chunk_ids=("missing",),
            supporting_anchors=("answer",),
        )
        audit = audit_calibration(FakeReader([make_chunk("c1", "answer")]), [question])
        self.assertFalse(audit["all_valid"])
        self.assertEqual(audit["items"][0]["missing_chunk_ids"], ["missing"])

    def test_negative_with_answer_is_invalid(self):
        question = CalibrationQuestion(
            id="n",
            question="q",
            label="unanswerable",
            expected_behavior="gate_fail",
            rationale="r",
            origin="o",
            absence_patterns=("secret",),
        )
        audit = audit_calibration(
            FakeReader([make_chunk("c1", "contains secret", source="other.md")]),
            [question],
        )
        self.assertFalse(audit["all_valid"])
        self.assertTrue(audit["items"][0]["answer_matches"])

    @unittest.skipUnless(
        settings.CALIBRATION_AUDIT.is_file(), "calibration audit not built"
    )
    def test_real_calibration_audit_valid(self):
        payload = json.loads(
            settings.CALIBRATION_AUDIT.read_text(encoding="utf-8")
        )
        self.assertTrue(payload["all_valid"])
        self.assertEqual(payload["counts"], {
            "answerable": 8,
            "unanswerable": 8,
            "total": 16,
        })
        self.assertEqual(payload["chunk_count"], 249)
        self.assertEqual(payload["document_count"], 10)
        self.assertEqual(len(payload["items"]), 16)


if __name__ == "__main__":
    unittest.main()
