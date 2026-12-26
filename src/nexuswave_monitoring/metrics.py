"""NEXUSWAVE-MONITORING - the last readings and the active alarms in the text format that Prometheus reads.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

from typing import Any

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _label(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _line(name: str, labels: dict[str, Any], value: float) -> str:
    inside = ",".join(f'{key}="{_label(item)}"' for key, item in labels.items())
    return f"{name}{{{inside}}} {value:.10g}"


def render(status: dict[str, Any]) -> str:
    """`status` is what `Station.status` answers. A node that stopped reporting has no readings here, only `lost`."""
    lines = ["# HELP nexuswave_reading Last reading of a node.", "# TYPE nexuswave_reading gauge"]
    for node in status["nodes"]:
        if not node["lost"]:
            lines += [_line("nexuswave_reading", {"node": node["node_id"], "metric": metric,
                                                  "simulated": int(node["simulated"])}, value)
                      for metric, value in sorted(node["metrics"].items())]
    lines += ["# HELP nexuswave_node_lost 1 while a node sends nothing.", "# TYPE nexuswave_node_lost gauge"]
    lines += [_line("nexuswave_node_lost", {"node": node["node_id"]}, int(node["lost"])) for node in status["nodes"]]
    lines += ["# HELP nexuswave_alarm_active Alarms that are active.", "# TYPE nexuswave_alarm_active gauge"]
    lines += [_line("nexuswave_alarm_active", {"node": alarm["node_id"], "code": alarm["code"], "severity": alarm["severity"],
                                               "silenced": int(alarm["silenced"]), "simulated": int(alarm["simulated"])}, 1)
              for alarm in status["active"]]
    return "\n".join(lines) + "\n"
