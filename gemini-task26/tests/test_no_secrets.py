import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {"__pycache__", ".venv", "venv", ".cache", ".git", "results"}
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
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("google-genai", text)
        self.assertNotIn("openai", text.lower())

    def test_no_models_archives_runtime_binaries_or_pycache(self):
        forbidden_suffixes = (".gguf", ".tar.gz", ".zip", ".pyc")
        for path in ROOT.rglob("*"):
            relative = path.relative_to(ROOT)
            self.assertNotIn("__pycache__", relative.parts)
            if path.is_file() and relative.parts[:1] != ("quarantine",):
                self.assertFalse(
                    path.name.endswith(forbidden_suffixes),
                    f"forbidden artifact: {relative}",
                )

    def test_hardware_baseline_has_no_private_identifiers(self):
        path = ROOT / "results" / "hardware" / "hardware.json"
        if not path.is_file():
            self.skipTest("hardware baseline not generated")
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("/Users/", text)
        lowered = text.lower()
        for marker in ("serial", "uuid", "platform_uuid"):
            self.assertNotIn(marker, lowered)


if __name__ == "__main__":
    unittest.main()
