from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from config import DEFAULT_PATHS, AppPaths
from errors import PreflightError
from preflight import (
    read_macho_architecture,
    require_preflight,
    run_preflight,
    sha256_file,
)
from tests.helpers import macho_arm64, macho_x86_64


class PreflightTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.model = self.root / "model.gguf"
        self.cli = self.root / "llama-cli"
        self.tokenizer = self.root / "llama-tokenize"
        self.model.write_bytes(b"model-bytes")
        self.cli.write_bytes(macho_x86_64(b"cli-bytes"))
        self.tokenizer.write_bytes(macho_x86_64(b"tokenizer-bytes"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def paths(self, **overrides) -> AppPaths:
        values = dict(
            model=self.model,
            llama_cli=self.cli,
            tokenizer=self.tokenizer,
            model_sha256=sha256_file(self.model),
            llama_cli_sha256=sha256_file(self.cli),
            tokenizer_sha256=sha256_file(self.tokenizer),
            model_size_bytes=self.model.stat().st_size,
            expected_arch="x86_64",
        )
        values.update(overrides)
        return AppPaths(**values)

    def test_successful_preflight(self) -> None:
        report = run_preflight(self.paths())
        self.assertTrue(report.ok)
        self.assertEqual(len(report.checks), 3)
        self.assertEqual([check.label for check in report.checks], [
            "model",
            "llama-cli",
            "llama-tokenize",
        ])
        self.assertTrue(all(check.ok for check in report.checks))
        self.assertFalse(report.checks[2].skipped)
        self.assertEqual(report.checks[1].arch, "x86_64")
        self.assertEqual(report.checks[2].arch, "x86_64")

    def test_missing_model(self) -> None:
        missing = self.root / "missing.gguf"
        report = run_preflight(self.paths(model=missing))
        self.assertFalse(report.ok)
        self.assertTrue(any("model missing" in error for error in report.errors))

    def test_wrong_model_hash(self) -> None:
        report = run_preflight(self.paths(model_sha256="0" * 64))
        self.assertFalse(report.ok)
        self.assertTrue(any("model SHA-256 mismatch" in e for e in report.errors))

    def test_wrong_architecture(self) -> None:
        self.cli.write_bytes(macho_arm64(b"cli-bytes"))
        report = run_preflight(self.paths())
        self.assertFalse(report.ok)
        self.assertTrue(any("architecture mismatch" in e for e in report.errors))
        self.assertEqual(report.checks[1].arch, "arm64")

    def test_symlink_is_rejected(self) -> None:
        link = self.root / "model-link.gguf"
        link.symlink_to(self.model)
        report = run_preflight(self.paths(model=link))
        self.assertFalse(report.ok)
        self.assertTrue(any("symlink" in e for e in report.errors))

    def test_optional_tokenizer_missing_is_warning(self) -> None:
        missing = self.root / "missing-tokenize"
        report = run_preflight(
            self.paths(tokenizer=missing), require_tokenizer=False
        )
        self.assertTrue(report.ok)
        token_check = [
            check for check in report.checks if check.label == "llama-tokenize"
        ][0]
        self.assertTrue(token_check.skipped)
        self.assertTrue(report.warnings)
        self.assertIn("optional", report.warnings[0])

    def test_required_tokenizer_missing_fails(self) -> None:
        missing = self.root / "missing-tokenize"
        report = run_preflight(
            self.paths(tokenizer=missing), require_tokenizer=True
        )
        self.assertFalse(report.ok)
        self.assertTrue(any("tokenize" in e and "missing" in e for e in report.errors))

    def test_required_tokenizer_wrong_hash_fails(self) -> None:
        report = run_preflight(
            self.paths(tokenizer_sha256="0" * 64), require_tokenizer=True
        )
        self.assertFalse(report.ok)
        self.assertTrue(any("SHA-256 mismatch" in e for e in report.errors))

    def test_present_tokenizer_wrong_hash_is_still_error(self) -> None:
        report = run_preflight(
            self.paths(tokenizer_sha256="0" * 64), require_tokenizer=False
        )
        self.assertFalse(report.ok)

    def test_model_missing_still_fails_without_tokenizer(self) -> None:
        report = run_preflight(
            self.paths(
                model=self.root / "missing.gguf",
                tokenizer=self.root / "missing-tokenize",
            ),
            require_tokenizer=False,
        )
        self.assertFalse(report.ok)
        self.assertTrue(any("model missing" in e for e in report.errors))

    def test_require_preflight_raises(self) -> None:
        report = run_preflight(self.paths(model_sha256="0" * 64))
        with self.assertRaises(PreflightError):
            require_preflight(report)

    def test_read_macho_architecture_rejects_text(self) -> None:
        text = self.root / "text.bin"
        text.write_text("not mach-o", encoding="utf-8")
        with self.assertRaises(PreflightError):
            read_macho_architecture(text)

    def test_default_paths_exist(self) -> None:
        # The real artifacts are present in this workspace; this is read-only.
        self.assertTrue(DEFAULT_PATHS.model.is_file())
        self.assertTrue(DEFAULT_PATHS.llama_cli.is_file())
        self.assertTrue(DEFAULT_PATHS.tokenizer.is_file())


if __name__ == "__main__":
    unittest.main()
