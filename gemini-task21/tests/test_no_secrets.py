import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {"__pycache__", ".venv", "venv", ".cache", "data", ".git"}
GOOGLE_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{35}")
OPENAI_KEY = re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")


def files():
    for path in ROOT.rglob("*"):
        if path.is_file() and not (SKIP & set(path.relative_to(ROOT).parts)):
            if path.suffix in {".py", ".md", ".txt", ".json", ".sh", ".lock"}:
                yield path


class NoSecretsTest(unittest.TestCase):
    def test_no_real_keys(self):
        for path in files():
            text = path.read_text(encoding="utf-8", errors="ignore")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertIsNone(GOOGLE_KEY.search(text))
                self.assertIsNone(OPENAI_KEY.search(text))

    def test_no_gemini_dependency(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("google-genai", requirements)
        for path in files():
            if path.suffix == ".py" and path.name != "test_no_secrets.py":
                text = path.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn("google.genai", text)
                self.assertNotIn("genai.Client", text)

    def test_gitignore(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for entry in (".venv/", ".cache/", "data/*.db", "__pycache__/"):
            self.assertIn(entry, text)

    def test_audit_report_has_no_raw_keys(self):
        path = ROOT / "results" / "corpus_audit.json"
        if path.is_file():
            payload = path.read_text(encoding="utf-8")
            self.assertIsNone(GOOGLE_KEY.search(payload))
            self.assertIsNone(OPENAI_KEY.search(payload))


if __name__ == "__main__":
    unittest.main()
