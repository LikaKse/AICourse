import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import build_index
from search import search
from statistics import write_comparison
from storage import IndexStore
from tests.fakes import FakeEmbedder


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = IndexStore(Path(self.tmp.name) / "indexes.db")
        self.embedder = FakeEmbedder()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_build_both_verify_compare_search(self):
        fixed = build_index("fixed", self.store, self.embedder, limit=2, rebuild=True)
        structural = build_index("structural", self.store, self.embedder, limit=2, rebuild=True)
        self.assertGreater(fixed.chunks, 0)
        self.assertGreater(structural.chunks, 0)
        self.assertEqual(self.store.resolve_active("fixed"), fixed.index_id)
        self.assertEqual(self.store.resolve_active("structural"), structural.index_id)
        verification = self.store.verify_all()
        self.assertTrue(verification["fixed"]["ok"], verification["fixed"]["errors"])
        self.assertTrue(verification["structural"]["ok"], verification["structural"]["errors"])
        data = write_comparison(self.store, Path(self.tmp.name) / "results")
        self.assertEqual(data["indexes"]["fixed"]["chunks"], fixed.chunks)
        results = search(self.store, "fixed", "тест", self.embedder, top_k=3)
        self.assertTrue(results)
        self.assertLessEqual(len(results), 3)

    def test_rebuild_fixed_does_not_touch_structural(self):
        old_fixed = build_index("fixed", self.store, self.embedder, limit=2, rebuild=True)
        structural = build_index("structural", self.store, self.embedder, limit=2, rebuild=True)
        new_fixed = build_index("fixed", self.store, self.embedder, limit=2, rebuild=True)
        self.assertNotEqual(old_fixed.index_id, new_fixed.index_id)
        self.assertEqual(self.store.resolve_active("fixed"), new_fixed.index_id)
        self.assertEqual(self.store.resolve_active("structural"), structural.index_id)
        self.assertEqual(self.store.get_index(old_fixed.index_id)["status"], "retired")
        self.assertTrue(self.store.read_chunks_by_build(old_fixed.index_id))

    def test_failed_rebuild_keeps_active_pointer(self):
        fixed = build_index("fixed", self.store, self.embedder, limit=2, rebuild=True)
        structural = build_index("structural", self.store, self.embedder, limit=2, rebuild=True)
        with patch.object(self.store, "integrity_check", return_value=["bad"]):
            with self.assertRaises(Exception):
                build_index("fixed", self.store, self.embedder, limit=2, rebuild=True)
        self.assertEqual(self.store.resolve_active("fixed"), fixed.index_id)
        self.assertEqual(self.store.resolve_active("structural"), structural.index_id)

    def test_same_fingerprint_is_skipped_without_rebuild(self):
        first = build_index("fixed", self.store, self.embedder, limit=2, rebuild=True)
        second = build_index("fixed", self.store, self.embedder, limit=2, rebuild=False)
        self.assertTrue(second.skipped)
        self.assertEqual(first.index_id, second.index_id)


if __name__ == "__main__":
    unittest.main()
