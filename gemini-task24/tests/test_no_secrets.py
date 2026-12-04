import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {"__pycache__", ".venv", "venv", ".cache", "results", ".git"}
GOOGLE_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{35}")
OPENAI_KEY = re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")


def files():
    for path in ROOT.rglob("*"):
        if path.is_file() and not (SKIP & set(path.relative_to(ROOT).parts)):
            if path.suffix in {".py", ".md", ".json", ".txt", ".lock", ".sh"}:
                yield path


class NoSecretsTest(unittest.TestCase):
    def test_no_real_keys(self):
        for path in files():
            text = path.read_text(encoding="utf-8", errors="ignore")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertIsNone(GOOGLE_KEY.search(text))
                self.assertIsNone(OPENAI_KEY.search(text))

    def test_no_env_files(self):
        self.assertFalse((ROOT / ".env").exists())
        self.assertFalse((ROOT / ".env.local").exists())

    def test_no_paid_api_dependency(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        package_lines = [
            line
            for line in requirements.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertNotIn("google-genai", "\n".join(package_lines))


if __name__ == "__main__":
    unittest.main()
