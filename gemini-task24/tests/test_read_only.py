import sqlite3
import unittest

import settings
from task21_reader import Task21Reader


class ReadOnlyTest(unittest.TestCase):
    @unittest.skipUnless(settings.TASK21_DB.is_file(), "Day21 DB not found")
    def test_hash_and_query_only(self):
        reader = Task21Reader(settings.TASK21_DB)
        try:
            before = reader.sha256()
            self.assertEqual(reader.active("structural").status, "ready")
            self.assertEqual(
                reader.connection.execute("PRAGMA query_only").fetchone()[0], 1
            )
            with self.assertRaises(sqlite3.OperationalError):
                reader.connection.execute("CREATE TABLE forbidden(x INTEGER)")
            after = reader.sha256()
            self.assertEqual(before, after)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
