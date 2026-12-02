import unittest

import task21_adapter


class ImportSafetyTest(unittest.TestCase):
    def test_no_task21_cli_storage_pipeline_imported(self):
        task21_adapter.load_e5_embedder  # attribute access only; no model load
        self.assertNotIn("storage", __import__("sys").modules)
        self.assertNotIn("pipeline", __import__("sys").modules)


if __name__ == "__main__":
    unittest.main()
