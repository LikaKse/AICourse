from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import models
from tests.helpers import build_gguf, make_spec


class ModelVerificationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_verified_fixture(self) -> None:
        path = build_gguf(self.root / "good.gguf")
        result = models.verify_model(make_spec(path))
        self.assertEqual(result.status, models.STATUS_VERIFIED)
        self.assertIsNone(result.blocked_reason)
        self.assertEqual(result.local_size, path.stat().st_size)
        self.assertEqual(result.local_sha256, make_spec(path).expected_sha256)
        self.assertTrue(all(item["ok"] is True for item in result.checks))

    def test_wrong_size_is_blocked(self) -> None:
        path = build_gguf(self.root / "size.gguf")
        result = models.verify_model(make_spec(path, expected_size=1))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("size", result.blocked_reason)

    def test_wrong_sha_is_blocked(self) -> None:
        path = build_gguf(self.root / "sha.gguf")
        result = models.verify_model(make_spec(path, expected_sha256="0" * 64))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("sha256", result.blocked_reason)

    def test_wrong_architecture_is_blocked(self) -> None:
        path = build_gguf(self.root / "arch.gguf", architecture="qwen2")
        result = models.verify_model(make_spec(path, architecture="llama"))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("architecture", result.blocked_reason)

    def test_wrong_file_type_is_blocked(self) -> None:
        path = build_gguf(self.root / "ftype.gguf", file_type=7)
        result = models.verify_model(make_spec(path, file_type=15))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("file_type", result.blocked_reason)

    def test_unpinned_revision_is_blocked(self) -> None:
        path = build_gguf(self.root / "rev.gguf")
        result = models.verify_model(make_spec(path, revision="main"))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("pinned_revision", result.blocked_reason)

    def test_missing_file_is_blocked_and_not_substituted(self) -> None:
        build_gguf(self.root / "other.gguf")
        missing = self.root / "missing.gguf"
        result = models.verify_model(make_spec(missing))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("file_exists", result.blocked_reason)
        self.assertIsNone(result.local_sha256)

    def test_missing_chat_template_is_blocked(self) -> None:
        path = build_gguf(self.root / "no-template.gguf", chat_template=None)
        result = models.verify_model(make_spec(path))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("chat_template", result.blocked_reason)

    def test_non_chatml_template_is_unknown(self) -> None:
        path = build_gguf(
            self.root / "plain.gguf",
            chat_template="{% for message in messages %}{{ message['content'] }}{% endfor %}",
        )
        result = models.verify_model(make_spec(path))
        self.assertEqual(result.status, models.STATUS_UNKNOWN)
        self.assertIn("chat_template", result.unknown_reason)

    def test_missing_tokenizer_metadata_is_blocked(self) -> None:
        path = self.root / "not-gguf.gguf"
        path.write_bytes(b"not a gguf at all")
        result = models.verify_model(make_spec(path))
        self.assertEqual(result.status, models.STATUS_BLOCKED)
        self.assertIn("gguf_parse", result.blocked_reason)

    def test_spec_validation_rejects_main(self) -> None:
        path = build_gguf(self.root / "spec.gguf")
        with self.assertRaises(models.VerificationError):
            models.validate_spec(make_spec(path, revision="main"))
        with self.assertRaises(models.VerificationError):
            models.validate_spec(make_spec(path, revision="latest"))

    def test_spec_validation_rejects_bad_sha(self) -> None:
        path = build_gguf(self.root / "spec-sha.gguf")
        with self.assertRaises(models.VerificationError):
            models.validate_spec(make_spec(path, expected_sha256="zz"))


if __name__ == "__main__":
    unittest.main()
