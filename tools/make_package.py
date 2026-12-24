#!/usr/bin/env python3
# NEXUSWAVE-MONITORING - the package the installer of NEXUSWAVE-SERVER takes: the source, the web page, the settings and the licence in
# nexuswave-monitoring-X.Y.Z.tgz. The same commit gives the same bytes (SOURCE_DATE_EPOCH).
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
#
#   python tools/make_package.py OUTPUT_FOLDER
import gzip
import json
import os
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def files(root: Path = ROOT) -> list[Path]:
    found = [*(root / "src" / "nexuswave_monitoring").rglob("*.py"), *(root / "config").glob("*.json"),
             *(root / "src" / "nexuswave_monitoring" / "web").glob("*"), root / "LICENSE"]
    return sorted(path for path in found if "__pycache__" not in path.parts)


def build(output: Path, root: Path = ROOT) -> Path:
    version = json.loads((root / "nexuswave.project.json").read_text(encoding="utf-8"))["version"]
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"nexuswave-monitoring-{version}.tgz"
    with open(package, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.GNU_FORMAT) as archive:
            for path in files(root):
                info = tarfile.TarInfo(path.relative_to(root).as_posix())
                info.size, info.mode, info.mtime = path.stat().st_size, 0o644, epoch
                with open(path, "rb") as handle:
                    archive.addfile(info, handle)
    return package


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: make_package.py OUTPUT_FOLDER")
    print(build(Path(sys.argv[1])))
