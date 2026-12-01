import unittest

from normalize import normalize_text


class NormalizeTest(unittest.TestCase):
    def test_trailing_newline_and_crlf(self):
        self.assertEqual(normalize_text("a\r\nb\r\n"), "a\nb\n")
        self.assertEqual(normalize_text("a\nb"), "a\nb\n")
        self.assertEqual(normalize_text("\ufeffa\n"), "a\n")

    def test_preserves_code_indentation(self):
        text = "def f():\n    return 1\n"
        self.assertEqual(normalize_text(text), text)


if __name__ == "__main__":
    unittest.main()
