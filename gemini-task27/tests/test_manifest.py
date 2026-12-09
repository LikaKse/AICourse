"""Offline consistency checks between config.py and model_manifest.json.

The manifest is tracked at the project root, while the 491 MB GGUF stays in the
git-ignored ``models/`` tree.  This test never hashes the GGUF; file integrity
is checked by the existing preflight.  Here the declared path, name, size, and
SHA-256 are compared with the configuration, and the manifest metadata is
checked for internal consistency.
"""

from __future__ import annotations

import json
import unittest

from config import MODEL_PATH, MODEL_SHA256, MODEL_SIZE_BYTES, PROJECT_ROOT

MANIFEST_PATH = PROJECT_ROOT / "model_manifest.json"
MODEL_DIR = PROJECT_ROOT / "models" / "qwen2.5-0.5b"


class ManifestConsistencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    def test_manifest_is_readable_regular_file(self) -> None:
        self.assertTrue(MANIFEST_PATH.is_file())
        self.assertFalse(MANIFEST_PATH.is_symlink())
        self.assertIsInstance(self.manifest, dict)

    def test_configured_path_matches_manifest_file_name(self) -> None:
        self.assertEqual(self.manifest["file_name"], MODEL_PATH.name)
        self.assertEqual(MODEL_PATH, MODEL_DIR / self.manifest["file_name"])
        self.assertEqual(MODEL_PATH.stem, self.manifest["model_id"])

    def test_configured_model_lives_inside_project_models(self) -> None:
        models_root = (PROJECT_ROOT / "models").resolve()
        self.assertTrue(MODEL_PATH.resolve().is_relative_to(models_root))
        self.assertTrue(MODEL_PATH.is_file())

    def test_size_and_sha256_match_config(self) -> None:
        self.assertEqual(MODEL_SIZE_BYTES, self.manifest["size_bytes"])
        self.assertEqual(MODEL_SHA256, self.manifest["sha256"])
        self.assertEqual(MODEL_SHA256, self.manifest["published_lfs_sha256"])

    def test_manifest_metadata_is_internally_consistent(self) -> None:
        self.assertEqual(self.manifest["format"], "GGUF")
        self.assertEqual(self.manifest["quantization"], "Q4_K_M")
        self.assertEqual(self.manifest["verification"], "PASS")
        self.assertIs(self.manifest["model_executed"], True)
        self.assertIn(
            self.manifest["quantization"].lower(),
            self.manifest["file_name"].lower(),
        )
        self.assertIn(self.manifest["commit_sha"], self.manifest["download_url"])
        self.assertIn(self.manifest["file_name"], self.manifest["download_url"])
        self.assertTrue(
            self.manifest["source_url"].endswith(self.manifest["repository"])
        )
        execution = self.manifest["execution_verification"]
        self.assertEqual(execution["verified_date_utc"], "2026-12-09")
        self.assertIn("b13044", execution["runtime"])
        self.assertIn("macOS", execution["platform"])
        self.assertIn("x86_64", execution["platform"])
        self.assertEqual(execution["backends"], ["cli", "server"])


if __name__ == "__main__":
    unittest.main()
