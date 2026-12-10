from __future__ import annotations

import io
import unittest

from main import run_cli


class MainTest(unittest.TestCase):
    def test_preflight(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(["--preflight"], output=out, error_output=err)
        self.assertEqual(code, 0, err.getvalue())
        text = out.getvalue()
        self.assertIn("[preflight] active: structural", text)
        self.assertIn("chunks/documents: 249/10", text)
        self.assertIn("control: 10 questions", text)
        self.assertIn("traps: 5 questions", text)

    def test_dry_run_top1(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--dry-run", "--question-id", "q01_mcp_servers", "--top-k", "1"],
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 0, err.getvalue())
        text = out.getvalue()
        self.assertIn("[dry-run] question: q01_mcp_servers", text)
        self.assertIn("[context] S1", text)
        self.assertIn("no model was started", text)

    def test_unknown_question_returns_error(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--dry-run", "--question-id", "missing"],
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 3)
        self.assertIn("[error]", err.getvalue())

    def test_no_flags_prints_help(self) -> None:
        out = io.StringIO()
        code = run_cli([], output=out, error_output=io.StringIO())
        self.assertEqual(code, 0)
        self.assertIn("Day28 M1 offline RAG skeleton", out.getvalue())


if __name__ == "__main__":
    unittest.main()
