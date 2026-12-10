from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

import config
import experiment
import models


def _load_day28_settings():
    path = config.DAY28_ROOT / "settings.py"
    spec = importlib.util.spec_from_file_location("day28_settings_readonly", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfigTest(unittest.TestCase):
    def test_three_pinned_specs(self) -> None:
        self.assertEqual(len(config.MODEL_SPECS), 3)
        keys = [spec.key for spec in config.MODEL_SPECS]
        self.assertEqual(len(set(keys)), 3)
        for spec in config.MODEL_SPECS:
            self.assertRegex(spec.revision, r"^[0-9a-f]{40}$")
            self.assertNotIn(spec.revision, {"main", "latest", "master", "HEAD"})
            self.assertRegex(spec.expected_sha256, r"^[0-9a-f]{64}$")
            self.assertGreater(spec.expected_size, 0)
            models.validate_spec(spec)

    def test_qwen_q4_uses_day27_file(self) -> None:
        spec = config.MODEL_SPECS_BY_KEY["qwen2.5-0.5b-instruct-q4_k_m"]
        self.assertEqual(spec.local_path, config.DAY27_MODEL)
        self.assertEqual(spec.provenance, "day27-existing")
        self.assertFalse(spec.download_required)

    def test_urls_are_pinned(self) -> None:
        for spec in config.MODEL_SPECS:
            self.assertIn(spec.revision, spec.url)
            self.assertNotIn("/resolve/main/", spec.url)
            self.assertNotIn("latest", spec.url)

    def test_matrix_shape(self) -> None:
        matrix = experiment.build_matrix()
        self.assertEqual(len(matrix), config.EXPECTED_MATRIX_CONFIGS)
        self.assertEqual(len({item["config_id"] for item in matrix}), 12)
        self.assertTrue(all(item["planned_runs"] == 10 for item in matrix))
        self.assertEqual(experiment.planned_runs(), 120)
        self.assertEqual(
            {(item["context_size"], item["prompt_id"]) for item in matrix},
            {(1024, "P1"), (1024, "P2"), (2048, "P1"), (2048, "P2")},
        )
        self.assertEqual(len({item["model_key"] for item in matrix}), 3)

    def test_generation_is_disabled_in_m2(self) -> None:
        self.assertFalse(config.ALLOW_MODEL_RUNS)
        self.assertEqual(experiment.main(["--run"]), 2)
        self.assertEqual(experiment.main(["--generate"]), 2)
        self.assertEqual(experiment.main(["--smoke"]), 2)

    def test_guard_thresholds_equal_day28(self) -> None:
        day28 = _load_day28_settings()
        self.assertEqual(config.GUARD_MIN_FREE_PAGES, day28.M2_MIN_FREE_PAGES)
        self.assertEqual(
            config.GUARD_MAX_SWAP_GROWTH_MB, day28.M2_MAX_SWAP_GROWTH_MB
        )
        self.assertEqual(config.GUARD_MIN_SWAP_FREE_MB, day28.M2_MIN_SWAP_FREE_MB)
        self.assertEqual(
            config.GUARD_CRITICAL_PRESSURE_LEVEL,
            day28.M2_CRITICAL_PRESSURE_LEVEL,
        )

    def test_m3_thresholds_are_mib(self) -> None:
        self.assertEqual(config.GUARD_START_RESERVE_MIB, 1536.0)
        self.assertEqual(config.GUARD_RUNTIME_FLOOR_MIB, 512.0)
        self.assertEqual(config.GUARD_MIN_SWAP_FREE_START_MB, 512.0)
        self.assertEqual(config.GUARD_MIN_SWAP_FREE_RUNTIME_MB, 128.0)
        self.assertFalse(hasattr(config, "GUARD_MIN_AVAILABLE_PAGES"))

    def test_ensure_writable_scope(self) -> None:
        allowed = config.ensure_writable(config.PROJECT_ROOT / "results" / "x.json")
        self.assertEqual(
            allowed, (config.PROJECT_ROOT / "results" / "x.json").resolve()
        )
        with self.assertRaises(PermissionError):
            config.ensure_writable(config.DAY28_ROOT / "README.md")
        with self.assertRaises(PermissionError):
            config.ensure_writable(config.REPO_ROOT / "main.py")
        with self.assertRaises(PermissionError):
            config.ensure_writable(Path("/tmp/outside.json"))


if __name__ == "__main__":
    unittest.main()
