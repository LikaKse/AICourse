import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import main


class CliTest(unittest.TestCase):
    def test_corpus_info(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main.main(["--corpus-info"])
        self.assertEqual(code, 0)
        self.assertIn("word_equivalent_pages", output.getvalue())

    def test_audit_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            with patch.object(main.config, "RESULTS_DIR", Path(tmp)):
                with redirect_stdout(output):
                    code = main.main(["--audit-corpus"])
            self.assertEqual(code, 0)
            self.assertIn("clean", output.getvalue())
            self.assertTrue((Path(tmp) / "corpus_audit.json").is_file())

    def test_verify_empty_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            with redirect_stdout(output):
                code = main.main(["--verify", "--db", str(Path(tmp) / "empty.db")])
            self.assertEqual(code, 1)
            self.assertIn("journal_mode", output.getvalue())

    def test_help(self):
        with self.assertRaises(SystemExit) as ctx:
            main.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
