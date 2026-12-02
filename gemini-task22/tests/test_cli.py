import io
import unittest
from contextlib import redirect_stderr

import main


class CliGuardTest(unittest.TestCase):
    def test_live_without_allow_is_rejected(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main.main(["--live"])
        self.assertEqual(code, 2)
        self.assertIn("--allow-live", err.getvalue())

    def test_max_live_above_hard_limit(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main.main(["--max-live-requests", "41"])
        self.assertEqual(code, 2)
        self.assertIn("max-live-requests", err.getvalue())

    def test_help(self):
        with self.assertRaises(SystemExit) as ctx:
            main.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
