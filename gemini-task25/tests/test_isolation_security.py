import hashlib
import shutil
import sqlite3
import sys
import unittest
from pathlib import Path

import chat_config
import chat_pipeline  # noqa: F401
from clients.memory_client import MemoryWorkerClient


def tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    if not root.exists():
        return digest.hexdigest()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode("utf-8"))
            digest.update(path.read_bytes())
    return digest.hexdigest()


class IsolationSecurityTest(unittest.TestCase):
    def test_parent_does_not_import_day24_modules(self):
        self.assertNotIn("settings", sys.modules)
        self.assertNotIn("models", sys.modules)
        self.assertNotIn("task21_reader", sys.modules)

    def test_parent_does_not_import_day15_memory(self):
        self.assertNotIn("memory", sys.modules)

    def test_day15_state_unchanged(self):
        before = tree_hash(chat_config.DAY15_ROOT / "state")
        state_dir = chat_config.STATE_DIR / "test_day15_isolation"
        client = MemoryWorkerClient(state_dir=state_dir)
        try:
            client.open()
            client.snapshot()
        finally:
            client.close()
            shutil.rmtree(state_dir, ignore_errors=True)
        after = tree_hash(chat_config.DAY15_ROOT / "state")
        self.assertEqual(before, after)

    def test_requirements_have_no_paid_api(self):
        text = (chat_config.PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("google-genai", text)

    def test_day21_db_unchanged(self):
        before = hashlib.sha256(chat_config.TASK21_DB.read_bytes()).hexdigest()
        conn = sqlite3.connect(f"file:{chat_config.TASK21_DB}?mode=ro", uri=True)
        try:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("SELECT COUNT(*) FROM chunks").fetchone()
        finally:
            conn.close()
        after = hashlib.sha256(chat_config.TASK21_DB.read_bytes()).hexdigest()
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
