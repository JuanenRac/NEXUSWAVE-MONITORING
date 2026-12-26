#!/usr/bin/env python3
"""NEXUSWAVE - builds, tests or runs a repository according to the files it carries.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.

Usage: nexuswave_project_tool.py {build|test|build-test|run} [repository]
Canonical copy in NEXUSWAVE-DOCS/tools; the other repositories carry a copy written by sync_common.py.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _program(name: str) -> str:
    return shutil.which(name) or name


def _run(command: list[str], root: Path) -> None:
    print("$ " + " ".join(command), flush=True)
    env = dict(os.environ)
    if (root / "src").is_dir():
        env["PYTHONPATH"] = str(root / "src")
    subprocess.run(command, cwd=root, env=env, check=True)


def _scripts(root: Path) -> dict[str, str]:
    package = root / "package.json"
    return json.loads(package.read_text(encoding="utf-8")).get("scripts", {}) if package.is_file() else {}


def _gradle(root: Path) -> list[list[str]]:
    wrapper = str(root / ("gradlew.bat" if os.name == "nt" else "gradlew"))
    if (root / "app").is_dir():
        return [[wrapper, "--no-daemon", ":app:testDebugUnitTest", ":app:assembleDebug"]]
    return [[wrapper, "--no-daemon", "test"], [wrapper, "--no-daemon", "-PnexuswaveWear", ":wear:assembleDebug"]]


def build(root: Path) -> None:
    if "build" in _scripts(root):
        _run([_program("npm"), "ci"], root)
        if "typecheck" in _scripts(root):
            _run([_program("npm"), "run", "typecheck"], root)
        _run([_program("npm"), "run", "build"], root)
    if (root / "tests" / "CMakeLists.txt").is_file():
        _run([_program("cmake"), "-S", "tests", "-B", "build/tests"], root)
        _run([_program("cmake"), "--build", "build/tests"], root)


def test(root: Path) -> None:
    scripts = _scripts(root)
    if "test" in scripts:
        if not (root / "node_modules").is_dir():
            _run([_program("npm"), "ci"], root)
        _run([_program("npm"), "test"], root)
    if (root / "tests" / "CMakeLists.txt").is_file():
        if not (root / "build" / "tests").is_dir():
            build(root)
        _run([_program("ctest"), "--test-dir", "build/tests", "--output-on-failure", "--no-tests=error"], root)
    if list((root / "tests").glob("test_*.py")):
        _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"], root)
    if (root / "gradlew").is_file():
        for command in _gradle(root):
            _run(command, root)


def run(root: Path) -> None:
    if "dev" in _scripts(root):
        _run([_program("npm"), "run", "dev"], root)
        return
    packages = [path.parent.name for path in (root / "src").glob("*/__main__.py")] if (root / "src").is_dir() else []
    if packages:
        _run([sys.executable, "-m", packages[0]], root)
        return
    print(f"{root.name}: there is nothing to run in this repository yet.")


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in {"build", "test", "build-test", "run"}:
        print(__doc__)
        return 2
    root = Path(argv[2] if len(argv) > 2 else ".").resolve()
    try:
        if argv[1] in {"build", "build-test"}:
            build(root)
        if argv[1] in {"test", "build-test"}:
            test(root)
        if argv[1] == "run":
            run(root)
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
