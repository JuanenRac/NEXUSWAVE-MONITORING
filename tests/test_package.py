"""NEXUSWAVE-MONITORING - the package the installer of the server takes.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import make_package  # noqa: E402


class PackageTest(unittest.TestCase):
    def test_what_is_unpacked_runs_on_its_own_and_is_the_same_every_time(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            package = make_package.build(folder / "one")
            self.assertEqual(package.read_bytes(), make_package.build(folder / "two").read_bytes())
            with tarfile.open(package) as archive:
                names = archive.getnames()
                for name in names:
                    self.assertTrue(name == "LICENSE" or name.startswith(("src/nexuswave_monitoring/", "config/")), name)
                self.assertIn("src/nexuswave_monitoring/__main__.py", names)
                self.assertIn("config/service.json", names)
                archive.extractall(folder / "installed", filter="data")
            done = subprocess.run(
                [sys.executable, "-m", "nexuswave_monitoring", "serve", "--dry-run"], input="", capture_output=True, text=True,
                env={**os.environ, "PYTHONPATH": str(folder / "installed" / "src")}, cwd=folder, timeout=60,
            )
            self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
