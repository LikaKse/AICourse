import os
import tempfile
import unittest
from pathlib import Path

from day26_hardware import scan_gguf_files


class HardwareScanTest(unittest.TestCase):
    def test_symlink_cannot_escape_allowlisted_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            allowed = root / "models"
            outside = root / "outside"
            allowed.mkdir()
            outside.mkdir()
            real = allowed / "real.gguf"
            real.write_bytes(b"real")
            secret = outside / "secret.gguf"
            secret.write_bytes(b"secret")
            link = allowed / "escape"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"symlink unavailable: {exc}")
            results = scan_gguf_files(
                [allowed], home=root, repo_root=root, limit=50
            )
            names = [item["name"] for item in results]
            self.assertIn("real.gguf", names)
            self.assertNotIn("secret.gguf", names)
            for item in results:
                self.assertFalse(str(item["location"]).startswith("/"))

    def test_missing_base_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(
                scan_gguf_files(
                    [root / "missing"], home=root, repo_root=root
                ),
                [],
            )


if __name__ == "__main__":
    unittest.main()
