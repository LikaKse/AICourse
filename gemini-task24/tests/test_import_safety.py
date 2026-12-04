import sys
import unittest

import main  # noqa: F401
import task21_reader  # noqa: F401


class ImportSafetyTest(unittest.TestCase):
    def test_no_day21_storage_or_pipeline(self):
        self.assertNotIn("storage", sys.modules)
        self.assertNotIn("pipeline", sys.modules)

    def test_no_google_genai_required(self):
        self.assertNotIn("google.genai", sys.modules)


if __name__ == "__main__":
    unittest.main()
