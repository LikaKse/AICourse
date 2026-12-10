from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

import settings
from models import ContextItem
from tests.helpers import make_chunk, make_question

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()
FORBIDDEN_IMPORT_RE = re.compile(
    r"^\s*(?:import|from)\s+("
    r"torch|transformers|sentence_transformers|google\.genai|openai|"
    r"requests|http\.client|socket|subprocess|anthropic|deepseek"
    r")\b"
)
FORBIDDEN_COMMAND_TOKENS = (
    "E5Embedder",
    "--allow-model-run",
)


class ImportIsolationTest(unittest.TestCase):
    def test_python_sources_have_no_model_or_network_imports(self) -> None:
        offenders: list[str] = []
        for path in ROOT.rglob("*.py"):
            if "__pycache__" in path.parts or path == SELF:
                continue
            text = path.read_text(encoding="utf-8")
            for line in text.splitlines():
                if (
                    path.name in {"llama_tokenizer.py", "memory_guard.py"}
                    and line.strip() == "import subprocess"
                ):
                    continue
                if FORBIDDEN_IMPORT_RE.match(line):
                    offenders.append(f"{path.relative_to(ROOT)}: {line.strip()}")
            if path.name not in {"test_import_isolation.py", "test_no_secrets.py"}:
                for token in FORBIDDEN_COMMAND_TOKENS:
                    if token == "E5Embedder" and path.name == "retrieval_e5.py":
                        continue
                    if token in text:
                        offenders.append(f"{path.relative_to(ROOT)}: {token}")
        self.assertEqual(offenders, [])

    def test_forbidden_modules_are_not_loaded(self) -> None:
        for name in (
            "torch",
            "transformers",
            "sentence_transformers",
            "google.genai",
            "openai",
            "requests",
        ):
            self.assertNotIn(name, sys.modules)

    def test_day21_storage_and_embeddings_are_not_imported(self) -> None:
        self.assertNotIn("storage", sys.modules)
        self.assertNotIn("embeddings", sys.modules)

    def test_prompts_do_not_contain_evaluation_fields(self) -> None:
        from prompts import build_user_prompt

        question = make_question()
        chunk = make_chunk()
        prompt = build_user_prompt(
            question.question,
            [ContextItem("S1", 1, 0.9, chunk)],
        )
        for token in (
            question.expected_answer,
            "required_facts",
            "forbidden",
            "expected_source",
        ):
            self.assertNotIn(token, prompt)

    def test_requirements_are_stdlib_only(self) -> None:
        lines = [
            line.strip()
            for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertEqual(lines, [])

    def test_demo_does_not_start_models(self) -> None:
        text = (ROOT / "demo.sh").read_text(encoding="utf-8")
        for token in ("llama-cli", "llama-server", "llama-tokenize", "--allow-model-run"):
            self.assertNotIn(token, text)

    def test_main_has_no_model_run_flag(self) -> None:
        text = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("--allow-model-run", text)


if __name__ == "__main__":
    unittest.main()
