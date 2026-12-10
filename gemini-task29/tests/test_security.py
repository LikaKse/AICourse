from __future__ import annotations

import re
import unittest
from pathlib import Path

import config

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
    re.compile(r"password\s*=\s*['\"]{1}[^'\"]{6,}"),
)


class SecurityTest(unittest.TestCase):
    def test_no_secret_patterns(self) -> None:
        offenders: list[str] = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or path == SELF:
                continue
            if path.suffix not in {".py", ".md", ".json", ".sh", ".txt"}:
                continue
            if "models" in path.parts and path.suffix == ".gguf":
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if any(pattern.search(text) for pattern in SECRET_PATTERNS):
                offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [])

    def test_no_env_files(self) -> None:
        found = [
            path.name
            for path in ROOT.rglob("*")
            if path.is_file()
            and (path.name == ".env" or path.name.startswith(".env."))
        ]
        self.assertEqual(found, [])

    def test_no_cloud_clients(self) -> None:
        text = "\n".join(
            path.read_text(encoding="utf-8")
            for path in ROOT.rglob("*.py")
            if "__pycache__" not in path.parts and "tests" not in path.parts
        )
        for token in ("google.genai", "openai", "anthropic", "requests"):
            self.assertNotIn(token, text)

    def test_m2_source_does_not_run_models(self) -> None:
        text = (ROOT / "experiment.py").read_text(encoding="utf-8")
        self.assertNotIn("run_guarded(", text)
        self.assertNotIn("Popen(", text)
        self.assertFalse(config.ALLOW_MODEL_RUNS)

    def test_read_only_upstream_paths(self) -> None:
        for root in config.READ_ONLY_ROOTS:
            self.assertTrue(root.is_dir(), f"missing read-only project: {root}")
            with self.assertRaises(PermissionError):
                config.ensure_writable(root / "probe.txt")


if __name__ == "__main__":
    unittest.main()
