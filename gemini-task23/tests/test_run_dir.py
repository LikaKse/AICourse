import tempfile
import unittest
from pathlib import Path

from experiment import RunExists, _run_dir


class RunDirectoryTest(unittest.TestCase):
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _run_dir(Path(tmp), "same")
            path.mkdir()
            with self.assertRaises(RunExists):
                _run_dir(Path(tmp), "same")


if __name__ == "__main__":
    unittest.main()
