#!/usr/bin/env bash
# NEXUSWAVE-MONITORING. Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/tools/nexuswave_project_tool.py" build-test "$here"
