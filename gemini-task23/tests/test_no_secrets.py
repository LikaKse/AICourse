import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {"__pycache__", ".venv", "venv", ".cache", "results", ".git"}
GOOGLE = re.compile(r"AIza[0-9A-Za-z_\-]{35}")
OPENAI = re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")


def files():
    for path in ROOT.rglob("*"):
        if path.is_file() and not (SKIP & set(path.relative_to(ROOT).parts)):
            if path.suffix in {".py", ".md", ".json", ".txt"}:
                yield path


class NoSecretsTest(unittest.TestCase):
    def test_no_keys(self):
        for path in files():
            text = path.read_text(encoding="utf-8", errors="ignore")
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertIsNone(GOOGLE.search(text))
                self.assertIsNone(OPENAI.search(text))

    def test_no_env(self):
        self.assertFalse((ROOT / ".env").exists())
        self.assertFalse((ROOT / ".env.local").exists())


if __name__ == "__main__":
    unittest.main()
