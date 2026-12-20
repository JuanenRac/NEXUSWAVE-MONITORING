"""NEXUSWAVE-MONITORING - command line of the service.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import argparse

from nexuswave_monitoring.alarms import AlarmEngine, Rule


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nexuswave-monitoring", description="Try an alarm rule with readings.")
    parser.add_argument("--high", type=float, required=True)
    parser.add_argument("values", type=float, nargs="+")
    args = parser.parse_args(argv)
    engine = AlarmEngine([Rule("value", high=args.high)])
    for value in args.values:
        event = engine.update("example", "value", value)
        if event:
            print(f"{event.kind}: {value}")
    return 0
