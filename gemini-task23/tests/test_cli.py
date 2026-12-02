import io
import unittest
from contextlib import redirect_stderr

import main


class CliTest(unittest.TestCase):
    def test_live_without_allow(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main.main(["--rewrite-provider", "live"])
        self.assertEqual(code, 2)
        self.assertIn("--allow-live", err.getvalue())

    def test_live_limit(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main.main(["--max-live-rewrites", "21"])
        self.assertEqual(code, 2)
        self.assertIn("hard limit", err.getvalue())

    def test_help(self):
        with self.assertRaises(SystemExit) as ctx:
            main.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
