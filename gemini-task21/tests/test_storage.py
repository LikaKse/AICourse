import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chunking import FixedChunker, StructuralChunker
from pipeline import config_for
from statistics import write_index_manifest
from storage import IndexStore
from tests.fakes import FakeEmbedder, FakeTokenizer, make_document
from token_budget import TokenBudget


def build(store: IndexStore, family: str, fingerprint: str, document=None):
    document = document or make_document(
        "# Doc\n\n## Section\n\nПервый абзац с достаточным количеством слов для теста.\n\n- one\n- two\n",
        fmt="markdown",
        title="Doc",
        source="doc.md",
    )
    cfg = config_for(family)
    if family == "fixed":
        chunks = FixedChunker(120, 20).chunk(document)
    else:
        chunks = StructuralChunker(120, 20).chunk(document)
    budget = TokenBudget(FakeTokenizer(), max_chars=cfg.chunk_size)
    chunks = budget.apply(chunks, {document.document_id: document})
    vectors = FakeEmbedder().embed_texts([budget.embedding_text(c) for c in chunks])
    index_id = store.write_build(
        config=cfg,
        corpus_hash="corpus-" + fingerprint,
        build_fingerprint=fingerprint,
        documents=[document],
        chunks=chunks,
        vectors=vectors,
    )
    return index_id, chunks


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.store = IndexStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_write_read_and_metadata(self):
        index_id, _ = build(self.store, "fixed", "fp1")
        self.assertEqual(self.store.resolve_active("fixed"), index_id)
        records = self.store.read_chunks("fixed")
        self.assertTrue(records)
        for record in records:
            self.assertTrue(record.source)
            self.assertTrue(record.title)
            self.assertTrue(record.section)
            self.assertTrue(record.chunk_id)
            self.assertEqual(record.strategy, "fixed")
            self.assertEqual(record.embedding_dim, 384)
        result = self.store.verify_metadata(index_id)
        self.assertTrue(result["ok"], result["errors"])

    def test_fixed_and_structural_are_independent(self):
        old_fixed, _ = build(self.store, "fixed", "fp1")
        structural_id, _ = build(self.store, "structural", "fp1")
        old_fixed_row = self.store.get_index(old_fixed)
        self.assertEqual(old_fixed_row["status"], "ready")
        new_fixed, _ = build(self.store, "fixed", "fp2")
        self.assertEqual(self.store.resolve_active("fixed"), new_fixed)
        self.assertEqual(self.store.resolve_active("structural"), structural_id)
        self.assertEqual(self.store.get_index(old_fixed)["status"], "retired")
        self.assertEqual(self.store.get_index(structural_id)["status"], "ready")
        self.assertTrue(self.store.read_chunks_by_build(old_fixed))
        self.assertNotEqual(
            self.store.get_index(old_fixed)["build_fingerprint"],
            self.store.get_index(new_fixed)["build_fingerprint"],
        )

    def test_failed_build_does_not_change_active(self):
        index_id, _ = build(self.store, "fixed", "fp1")
        with patch.object(self.store, "integrity_check", return_value=["bad"]):
            with self.assertRaises(Exception):
                build(self.store, "fixed", "fp2")
        self.assertEqual(self.store.resolve_active("fixed"), index_id)
        self.assertEqual(self.store.get_index(index_id)["status"], "ready")

    def test_delete_document_is_restricted(self):
        index_id, _ = build(self.store, "fixed", "fp1")
        document_id = self.store.conn.execute(
            "SELECT document_id FROM chunks WHERE index_id=? LIMIT 1", (index_id,)
        ).fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.conn.execute("DELETE FROM documents WHERE document_id=?", (document_id,))

    def test_orphan_is_detected_on_base_tables_not_view(self):
        index_id, _ = build(self.store, "fixed", "fp1")
        self.store.conn.execute("PRAGMA foreign_keys=OFF")
        self.store.conn.execute(
            "INSERT INTO index_documents (index_id, document_id, chunk_count) VALUES (?, ?, ?)",
            (index_id, "missing-document", 0),
        )
        self.store.conn.execute("PRAGMA foreign_keys=ON")
        self.assertTrue(self.store.foreign_key_check())
        self.assertEqual(self.store.orphan_counts()["index_documents_without_document"], 1)
        view_count = self.store.conn.execute("SELECT COUNT(*) FROM v_chunks").fetchone()[0]
        base_count = self.store.conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        self.assertEqual(view_count, base_count)
        result = self.store.verify_metadata(index_id)
        self.assertFalse(result["ok"])

    def test_index_manifest_from_temp_db(self):
        fixed_id, _ = build(self.store, "fixed", "fp1")
        structural_id, _ = build(self.store, "structural", "fp1")
        with tempfile.TemporaryDirectory() as tmp:
            payload = write_index_manifest(self.store, Path(tmp))
            path = Path(tmp) / "index_manifest.json"
            self.assertTrue(path.is_file())
            self.assertEqual(payload["fixed"]["active_index_id"], fixed_id)
            self.assertEqual(payload["structural"]["active_index_id"], structural_id)
            self.assertEqual(len(payload["fixed"]["history"]), 1)

    def test_wal_and_connection_pragmas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db.sqlite"
            store = IndexStore(path)
            try:
                self.assertEqual(store.journal_mode(), "wal")
                conn = store.connect()
                try:
                    self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                    self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
                finally:
                    conn.close()
            finally:
                store.close()
        memory = IndexStore(":memory:")
        try:
            self.assertEqual(memory.journal_mode(), "memory")
        finally:
            memory.close()

    def test_prune_only_retired_family(self):
        old_fixed, _ = build(self.store, "fixed", "fp1")
        new_fixed, _ = build(self.store, "fixed", "fp2")
        structural_id, _ = build(self.store, "structural", "fp1")
        self.assertEqual(self.store.get_index(old_fixed)["status"], "retired")
        removed = self.store.prune("fixed")
        self.assertEqual(removed, 1)
        with self.assertRaises(Exception):
            self.store.get_index(old_fixed)
        self.assertEqual(self.store.resolve_active("fixed"), new_fixed)
        self.assertEqual(self.store.resolve_active("structural"), structural_id)


if __name__ == "__main__":
    unittest.main()
