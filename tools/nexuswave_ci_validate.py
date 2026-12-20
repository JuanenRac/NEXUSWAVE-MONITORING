#!/usr/bin/env python3
"""NEXUSWAVE - checks the manifest, the versions, the changelog, the eight READMEs and the pictures.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.

Canonical copy in NEXUSWAVE-DOCS/tools; the other repositories carry a copy written by sync_common.py.
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

LANGS = ["", "_spa", "_deu", "_fra", "_ita", "_jpn", "_zho", "_por"]
MANIFEST_KEYS = ["schema_version", "ecosystem", "name", "version", "role", "stack", "technologies",
                 "deployment_target", "maturity", "evidence",
                 "hardware_bound", "family", "parent", "native_version", "build", "notes"]
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def native_versions(root: Path) -> dict[str, str]:
    """Every version a native package file declares, keyed by that file."""
    found: dict[str, str] = {}
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', _read(pyproject))
        found["pyproject.toml"] = match.group(1) if match else "missing"
    for name in ("package.json", "package-lock.json"):
        path = root / name
        if path.is_file():
            found[name] = json.loads(_read(path)).get("version", "missing")
    for name in ("app/build.gradle.kts", "wear/build.gradle.kts"):
        path = root / name
        if path.is_file():
            match = re.search(r'versionName\s*=\s*"([^"]+)"', _read(path))
            found[name] = match.group(1) if match else "missing"
    gradle = root / "build.gradle.kts"
    if gradle.is_file():
        match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', _read(gradle))
        if match:
            found["build.gradle.kts"] = match.group(1)
    return found


def check(root: Path) -> list[str]:
    """Returns the list of problems; an empty list means the repository passes."""
    problems: list[str] = []
    manifest_path = root / "nexuswave.project.json"
    if not manifest_path.is_file():
        return ["nexuswave.project.json is missing"]
    manifest = json.loads(_read(manifest_path))
    problems += [f"manifest: key {key!r} is missing" for key in MANIFEST_KEYS if key not in manifest]
    version = str(manifest.get("version", ""))
    if not VERSION_RE.match(version):
        problems.append(f"manifest: version {version!r} is not major.minor.patch")
    if manifest.get("name") != root.name:
        problems.append(f"manifest: name {manifest.get('name')!r} must match the directory {root.name!r}")
    if manifest.get("native_version") != version:
        problems.append("manifest: native_version differs from version")
    for source, value in native_versions(root).items():
        if value != version:
            problems.append(f"{source}: version {value!r} differs from the manifest {version!r}")

    changelog = root / "CHANGELOG.md"
    text = _read(changelog) if changelog.is_file() else ""
    if "## [Unreleased]" not in text:
        problems.append("CHANGELOG.md: no [Unreleased] section")
    if f"## [{version}]" not in text:
        problems.append(f"CHANGELOG.md: no section for {version}")

    for name in ("LICENSE", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", "SUPPORT.md"):
        if not (root / name).is_file():
            problems.append(f"{name} is missing")

    headings: dict[str, int] = {}
    for suffix in LANGS:
        name = f"README{suffix}.md"
        path = root / name
        if not path.is_file():
            problems.append(f"{name} is missing")
            continue
        body = _read(path)
        headings[name] = len(re.findall(r"(?m)^## ", body))
        for other in LANGS:
            if other != suffix and f'README{other}.md"' not in body and f"(README{other}.md)" not in body:
                problems.append(f"{name}: no link to README{other}.md")
        for target in re.findall(r'<img[^>]+src="([^"]+)"', body):
            if not target.startswith("http") and not (root / target).is_file():
                problems.append(f"{name}: picture {target} does not exist")
    if len(set(headings.values())) > 1:
        problems.append(f"READMEs differ in number of sections: {headings}")

    for svg in sorted((root / "images").glob("*.svg")):
        try:
            ET.parse(svg)
        except ET.ParseError as error:
            problems.append(f"images/{svg.name}: invalid XML ({error})")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else Path(__file__).resolve().parents[1]
    problems = check(root)
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"{root.name}: {'PASS' if not problems else 'FAIL'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
