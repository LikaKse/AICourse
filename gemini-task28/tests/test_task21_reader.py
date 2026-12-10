from __future__ import annotations

import sqlite3
import unittest

import settings
from task21_reader import Task21Reader, Task21ReadError


class Task21ReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reader = Task21Reader()
        cls.sha_before = cls.reader.sha256()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.reader.close()

    def test_db_hash_matches_expected(self) -> None:
        self.assertEqual(self.sha_before, settings.EXPECTED_DB_SHA256)

    def test_query_only_is_enabled(self) -> None:
        self.assertEqual(self.reader.query_only(), 1)

    def test_active_structural_index_and_fingerprint(self) -> None:
        active = self.reader.active()
        self.assertEqual(active.index_id, settings.EXPECTED_INDEX_ID)
        self.assertEqual(active.build_fingerprint, settings.EXPECTED_BUILD_FINGERPRINT)
        self.assertEqual(active.family, "structural")
        self.assertEqual(active.status, "ready")
        self.assertEqual(active.chunk_count, 249)
        self.assertEqual(active.document_count, 10)

    def test_read_all_chunks(self) -> None:
        active, chunks = self.reader.read_chunks()
        self.assertEqual(active.chunk_count, len(chunks))
        self.assertEqual(len({item.chunk_id for item in chunks}), len(chunks))

    def test_full_text_is_not_truncated_to_500(self) -> None:
        _, chunks = self.reader.read_chunks()
        self.assertTrue(any(len(item.text) > 500 for item in chunks))
        self.assertEqual(max(len(item.text) for item in chunks), 999)

    def test_document_coverage(self) -> None:
        coverage = self.reader.document_coverage()
        self.assertEqual(sum(coverage.values()), 249)
        self.assertEqual(len(coverage), 10)

    def test_verify_ok(self) -> None:
        report = self.reader.verify()
        self.assertTrue(report["ok"])
        self.assertEqual(report["db_sha256"], settings.EXPECTED_DB_SHA256)
        self.assertEqual(report["active"]["index_id"], settings.EXPECTED_INDEX_ID)

    def test_wrong_fingerprint_is_rejected(self) -> None:
        with Task21Reader(expected_build_fingerprint="bad") as reader:
            with self.assertRaises(Task21ReadError):
                reader.active()

    def test_hash_unchanged_after_reads(self) -> None:
        self.reader.verify()
        self.reader.read_chunks()
        self.assertEqual(self.reader.sha256(), self.sha_before)

    def test_database_is_not_writable(self) -> None:
        with self.assertRaises(sqlite3.OperationalError):
            self.reader.connection.execute(
                "UPDATE chunks SET text = text WHERE 0"
            )


if __name__ == "__main__":
    unittest.main()
