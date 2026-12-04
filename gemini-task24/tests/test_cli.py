import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import main
from experiment import RunExists, _run_dir


class CliTest(unittest.TestCase):
    def test_help(self):
        with self.assertRaises(SystemExit) as ctx:
            main.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_no_live_flag(self):
        err = io.StringIO()
        with redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                main.main(["--live"])
        self.assertEqual(ctx.exception.code, 2)

    def test_estimate_only(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main.main(["--estimate-only"])
        self.assertEqual(code, 0)
        self.assertIn("live_requests", out.getvalue())

    def test_run_dir_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _run_dir(Path(tmp), "same")
            path.mkdir()
            with self.assertRaises(RunExists):
                _run_dir(Path(tmp), "same")


if __name__ == "__main__":
    unittest.main()
