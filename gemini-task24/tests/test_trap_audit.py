import json
import unittest
from pathlib import Path

import settings
from guards import StaleTrapAuditError, validate_trap_audit
from models import ActiveIndex, SourceChunk, TrapQuestion
from scripts.audit_traps import audit_traps
from task21_reader import Task21Reader


def make_chunk(chunk_id, text, source):
    return SourceChunk(
        chunk_id=chunk_id,
        document_id=f"doc-{source}",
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
        active = ActiveIndex(
            index_id="idx",
            family=family,
            build_fingerprint="f",
            status="ready",
            chunk_count=len(self.chunks),
            document_count=len({chunk.source for chunk in self.chunks}),
        )
        return active, self.chunks, None

    def document_coverage(self, index_id):
        result = {}
        for chunk in self.chunks:
            result[chunk.source] = result.get(chunk.source, 0) + 1
        return result

    def sha256(self):
        return "fake-sha"


def trap(**overrides):
    values = {
        "id": "t",
        "category": "test",
        "question": "q",
        "why_unanswerable": "no answer",
        "absence_patterns": ("secret",),
        "similar_evidence_patterns": ("near",),
        "similar_evidence": ("near",),
        "correct_refusal": "...",
    }
    values.update(overrides)
    return TrapQuestion(**values)


class TrapAuditTest(unittest.TestCase):
    def test_answer_in_other_document_is_invalid(self):
        reader = FakeReader([
            make_chunk("c1", "near evidence", "a.md"),
            make_chunk("c2", "the secret answer is here", "b.md"),
        ])
        audit = audit_traps(reader, [trap()], family="structural")
        self.assertFalse(audit["all_valid"])
        item = audit["traps"][0]
        self.assertEqual(item["status"], "invalid")
        self.assertTrue(item["replacement_required"])
        self.assertEqual(item["answer_matches"][0]["source"], "b.md")

    def test_near_miss_evidence_is_saved(self):
        reader = FakeReader([make_chunk("c1", "near evidence only", "a.md")])
        audit = audit_traps(reader, [trap()], family="structural")
        self.assertTrue(audit["all_valid"])
        self.assertTrue(audit["traps"][0]["near_misses"])

    def test_cyrillic_casefold(self):
        reader = FakeReader([make_chunk("c1", "Профиль D описан здесь", "a.md")])
        audit = audit_traps(
            reader,
            [trap(absence_patterns=("профил\\w*\\s+d\\b",))],
            family="structural",
        )
        self.assertFalse(audit["all_valid"])

    @unittest.skipUnless(settings.TRAP_AUDIT.is_file(), "trap audit not built")
    def test_real_trap_audit_is_valid(self):
        payload = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
        self.assertTrue(payload["all_valid"])
        self.assertEqual(payload["chunk_count"], 249)
        self.assertEqual(payload["document_count"], 10)

    @unittest.skipUnless(
        settings.TASK21_DB.is_file() and settings.TRAP_AUDIT.is_file(),
        "DB or audit not found",
    )
    def test_guard_accepts_current_audit(self):
        audit = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
        reader = Task21Reader(settings.TASK21_DB)
        try:
            guard = validate_trap_audit(audit, reader)
        finally:
            reader.close()
        self.assertEqual(guard["status"], "valid")

    @unittest.skipUnless(
        settings.TASK21_DB.is_file() and settings.TRAP_AUDIT.is_file(),
        "DB or audit not found",
    )
    def test_guard_rejects_changed_index(self):
        audit = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
        audit["index_id"] = "other-index"
        reader = Task21Reader(settings.TASK21_DB)
        try:
            with self.assertRaises(StaleTrapAuditError):
                validate_trap_audit(audit, reader)
        finally:
            reader.close()

    @unittest.skipUnless(
        settings.TASK21_DB.is_file() and settings.TRAP_AUDIT.is_file(),
        "DB or audit not found",
    )
    def test_guard_rejects_changed_db_hash(self):
        audit = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
        audit["db_sha256"] = "0" * 64
        reader = Task21Reader(settings.TASK21_DB)
        try:
            with self.assertRaises(StaleTrapAuditError):
                validate_trap_audit(audit, reader)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
