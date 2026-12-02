import sys
import unittest

import task21_reader


class ImportSafetyTest(unittest.TestCase):
    def test_no_day21_cli_storage_pipeline(self):
        task21_reader.load_e5_embedder  # attribute access, no model load
        self.assertNotIn("storage", sys.modules)
        self.assertNotIn("pipeline", sys.modules)


if __name__ == "__main__":
    unittest.main()
