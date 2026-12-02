import unittest
from pathlib import Path

import settings
from task21_adapter import Task21Reader


class ReadOnlyTest(unittest.TestCase):
    @unittest.skipUnless(settings.TASK21_DB.is_file(), "Day21 DB not found")
    def test_day21_db_hash_unchanged(self):
        reader = Task21Reader(settings.TASK21_DB)
        try:
            before = reader.sha256()
            fixed = reader.active("fixed")
            structural = reader.active("structural")
            self.assertEqual(fixed.status, "ready")
            self.assertEqual(structural.status, "ready")
            self.assertEqual(reader.connection.execute("PRAGMA query_only").fetchone()[0], 1)
            after = reader.sha256()
            self.assertEqual(before, after)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
