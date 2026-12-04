import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

import chat_config
from clients.rag_client import RagWorkerClient
from ipc import IPCError


class SourcesContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rag = RagWorkerClient()
        cls.rag.start()
        cls.rag.health()

    @classmethod
    def tearDownClass(cls):
        cls.rag.close()

    def _retrieve(self, question="filesystem --read-only --confine-roots ограничения"):
        result = self.rag.retrieve(question, top_k=5)
        self.assertTrue(result["evidence"])
        return result

    def _quote(self, result, rank=1):
        item = next(item for item in result["evidence"] if item["rank"] == rank)
        return item["text"][:120].strip(), f"S{rank}"

    def test_exact_source_and_quote(self):
        result = self._retrieve()
        quote, label = self._quote(result)
        validated = self.rag.validate_answer(
            retrieval_id=result["retrieval_id"],
            question_id="test",
            answer=f"{quote} [{label}]",
            quotes=[{"text": quote, "source_label": label}],
        )
        self.assertTrue(validated["sources"])
        self.assertEqual(validated["sources"][0]["chunk_id"], result["evidence"][0]["chunk_id"])

    def test_retrieval_id_consumed(self):
        result = self._retrieve()
        quote, label = self._quote(result)
        self.rag.validate_answer(
            retrieval_id=result["retrieval_id"],
            question_id="test",
            answer=f"{quote} [{label}]",
            quotes=[{"text": quote, "source_label": label}],
        )
        with self.assertRaises(IPCError) as ctx:
            self.rag.validate_answer(
                retrieval_id=result["retrieval_id"],
                question_id="test",
                answer=f"{quote} [{label}]",
                quotes=[{"text": quote, "source_label": label}],
            )
        self.assertIn("RETRIEVAL_ID_CONSUMED", str(ctx.exception))

    def test_unknown_label_rejected(self):
        result = self._retrieve()
        quote, _ = self._quote(result)
        with self.assertRaises(IPCError):
            self.rag.validate_answer(
                retrieval_id=result["retrieval_id"],
                question_id="test",
                answer=f"{quote} [S99]",
                quotes=[{"text": quote, "source_label": "S99"}],
            )

    def test_parent_cannot_supply_evidence(self):
        result = self._retrieve()
        quote, label = self._quote(result)
        with self.assertRaises(IPCError) as ctx:
            self.rag._ipc.request(
                "validate_answer",
                {
                    "retrieval_id": result["retrieval_id"],
                    "question_id": "test",
                    "answer": f"{quote} [{label}]",
                    "quotes": [{"text": quote, "source_label": label}],
                    "evidence": result["evidence"],
                },
            )
        self.assertIn("PROTOCOL_INVALID", str(ctx.exception))

    def test_evidence_isolated_between_retrievals(self):
        first = self._retrieve("filesystem --read-only --confine-roots ограничения")
        second = self._retrieve("build_report отчёты агрегаты")
        quote, label = self._quote(first)
        with self.assertRaises(IPCError):
            self.rag.validate_answer(
                retrieval_id=second["retrieval_id"],
                question_id="test",
                answer=f"{quote} [{label}]",
                quotes=[{"text": quote, "source_label": label}],
            )

    def test_active_index_change_rejected(self):
        with tempfile.TemporaryDirectory(dir=chat_config.STATE_DIR) as tmp:
            db = Path(tmp) / "indexes.db"
            shutil.copy2(chat_config.TASK21_DB, db)
            rag = RagWorkerClient(db_path=db)
            rag.start()
            try:
                rag.health()
                result = rag.retrieve("filesystem --read-only --confine-roots ограничения")
                quote, label = self._quote(result)
                conn = sqlite3.connect(db)
                try:
                    fixed = conn.execute(
                        "SELECT index_id FROM index_runs "
                        "WHERE index_family='fixed' AND status='ready'"
                    ).fetchone()[0]
                    conn.execute(
                        "UPDATE active_indexes SET index_id=? WHERE index_family='structural'",
                        (fixed,),
                    )
                    conn.commit()
                finally:
                    conn.close()
                with self.assertRaises(IPCError) as ctx:
                    rag.validate_answer(
                        retrieval_id=result["retrieval_id"],
                        question_id="test",
                        answer=f"{quote} [{label}]",
                        quotes=[{"text": quote, "source_label": label}],
                    )
                self.assertIn("INDEX_CHANGED", str(ctx.exception))
            finally:
                rag.close()

    def test_unknown_retrieval_id_rejected(self):
        with self.assertRaises(IPCError) as ctx:
            self.rag.validate_answer(
                retrieval_id="ret_unknown",
                question_id="test",
                answer="x [S1]",
                quotes=[{"text": "x", "source_label": "S1"}],
            )
        self.assertIn("UNKNOWN_RETRIEVAL_ID", str(ctx.exception))

    def test_expired_retrieval_id_rejected(self):
        rag = RagWorkerClient(ttl_seconds=0.05)
        rag.start()
        try:
            rag.health()
            result = rag.retrieve("filesystem --read-only --confine-roots ограничения")
            time.sleep(0.2)
            with self.assertRaises(IPCError) as ctx:
                quote, label = self._quote(result)
                rag.validate_answer(
                    retrieval_id=result["retrieval_id"],
                    question_id="test",
                    answer=f"{quote} [{label}]",
                    quotes=[{"text": quote, "source_label": label}],
                )
            self.assertIn("EXPIRED_RETRIEVAL_ID", str(ctx.exception))
        finally:
            rag.close()


if __name__ == "__main__":
    unittest.main()
