from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

SECRET_PATTERNS = (
    re.compile(r"sk" + r"-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp" + r"_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA" + r"[0-9A-Z]{16}"),
    re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
    re.compile(r"GEMINI_API_KEY\s*=\s*(?!\.{2,}|<|\$|['\"])[A-Za-z0-9_\-]{20,}"),
    re.compile(r"DEEPSEEK_API_KEY\s*=\s*(?!\.{2,}|<|\$|['\"])[A-Za-z0-9_\-]{20,}"),
    re.compile(r"api[_-]?key\s*=\s*['\"][^'\"]{8,}"),
    re.compile(r"password\s*=\s*['\"][^'\"]{6,}"),
)


class NoSecretsTest(unittest.TestCase):
    def test_no_secret_patterns(self) -> None:
        offenders: list[str] = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or path == SELF:
                continue
            if path.suffix not in {".py", ".md", ".json", ".sh", ".txt", ".lock"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    offenders.append(str(path.relative_to(ROOT)))
                    break
        self.assertEqual(offenders, [])

    def test_no_env_or_key_files(self) -> None:
        found = [
            path.name
            for path in ROOT.rglob("*")
            if path.is_file()
            and (
                path.name == ".env"
                or path.name.startswith(".env.")
                or path.suffix in {".pem", ".key"}
            )
        ]
        self.assertEqual(found, [])

    def test_no_cloud_client_imports(self) -> None:
        text = "\n".join(
            path.read_text(encoding="utf-8")
            for path in ROOT.rglob("*.py")
            if "__pycache__" not in path.parts
            and "tests" not in path.parts
            and path != SELF
        )
        for token in ("google.genai", "openai", "anthropic", "deepseek"):
            self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
