import tempfile
import unittest
from pathlib import Path

from loaders import DocumentLoadError, load_document


class LoaderTest(unittest.TestCase):
    def test_text_markdown_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("hello text", encoding="utf-8")
            (root / "a.md").write_text("# Title\n\ntext", encoding="utf-8")
            (root / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            self.assertEqual(load_document(root / "a.txt", "text").format, "text")
            self.assertEqual(load_document(root / "a.md", "markdown").format, "markdown")
            self.assertEqual(load_document(root / "a.py", "python").format, "python")

    def test_missing_or_bad_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.pdf"
            path.write_bytes(b"not a pdf")
            with self.assertRaises(DocumentLoadError):
                load_document(path, "pdf")


if __name__ == "__main__":
    unittest.main()
