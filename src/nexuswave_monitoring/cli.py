"""NEXUSWAVE-MONITORING - command line of the service.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import argparse
import math
import sys

from nexuswave_monitoring import run
from nexuswave_monitoring.alarms import AlarmEngine, Rule


def finite(text: str) -> float:
    """A command line number: NaN and infinity are refused."""
    value = float(text)
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(f"{text!r} is not a finite number")
    return value


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] in (["serve"], ["report"]):
        return run.main(arguments)
    parser = argparse.ArgumentParser(prog="nexuswave-monitoring", description="Try an alarm rule with readings.")
    parser.add_argument("--high", type=finite, required=True)
    parser.add_argument("values", type=finite, nargs="+")
    args = parser.parse_args(arguments)
    engine = AlarmEngine([Rule("value", high=args.high)])
    for value in args.values:
        event = engine.update("example", "value", value)
        if event:
            print(f"{event.kind}: {value}")
    return 0
