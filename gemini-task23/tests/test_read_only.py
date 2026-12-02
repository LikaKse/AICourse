import unittest
from pathlib import Path

import settings
from task21_reader import Task21Reader


class ReadOnlyTest(unittest.TestCase):
    @unittest.skipUnless(settings.TASK21_DB.is_file(), "Day21 DB not found")
    def test_hash_and_query_only(self):
        reader = Task21Reader(settings.TASK21_DB)
        try:
            before = reader.sha256()
            self.assertEqual(reader.active("fixed").status, "ready")
            self.assertEqual(reader.active("structural").status, "ready")
            self.assertEqual(reader.connection.execute("PRAGMA query_only").fetchone()[0], 1)
            after = reader.sha256()
            self.assertEqual(before, after)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
