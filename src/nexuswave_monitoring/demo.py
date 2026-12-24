"""NEXUSWAVE-MONITORING - made-up readings, to look at the service without equipment.

Every message says `"simulated": true`. The same seed and time give the same readings.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import math
import random
from typing import Any

from nexuswave_monitoring.station import Station

# node: metric: (centre, swing, noise)
NODES = {
    "sim-mpx-1": {"level_dbfs": (-12.0, 3.0, 0.8), "deviation_khz": (66.0, 5.0, 1.5), "pilot_percent": (9.0, 0.2, 0.05),
                  "rds_percent": (2.5, 0.2, 0.05)},
    "sim-processor-1": {"temperature": (44.0, 6.0, 0.4), "buffer_fill": (0.55, 0.12, 0.02),
                        "clock_drift_ppm": (4.0, 6.0, 1.0)},
}
# (start and length as seconds before "now", node, metric, value): what makes alarms in the past
EPISODES = (
    (170_000, 600, "sim-processor-1", "temperature", 63.0),
    (90_000, 90, "sim-mpx-1", "level_dbfs", -61.0),
    (52_000, 240, "sim-mpx-1", "deviation_khz", 78.5),
    (21_000, 420, "sim-processor-1", "temperature", 62.5),
    (7_200, 45, "sim-mpx-1", "level_dbfs", -58.0),
    (2_100, 120, "sim-mpx-1", "deviation_khz", 77.0),
    (600, 100_000, "sim-mpx-1", "rds_percent", 0.6),
)


def messages(moment: float, now: float, noise: random.Random) -> list[dict[str, Any]]:
    out = []
    for node, metrics in NODES.items():
        values = {}
        for index, (metric, (centre, swing, spread)) in enumerate(metrics.items()):
            wave = math.sin(moment / (900 + 700 * index) + index) * 0.7 + math.sin(moment / 97 + 2 * index) * 0.3
            value = centre + swing * wave + noise.uniform(-spread, spread)
            for ago, length, episode_node, episode_metric, level in EPISODES:
                if (node, metric) == (episode_node, episode_metric) and 0 <= moment - (now - ago) < length:
                    value = level + noise.uniform(-spread, spread) * 0.2
            values[metric] = round(value, 3)
        out.append({
            "msg_type": "audio.mpx.status", "timestamp_ms": int(moment * 1000), "source": node,
            "payload": {"node_id": node, "metrics": values, "simulated": True},
        })
    return out


def fill(station: Station, now: float, noise: random.Random, hours: int = 72, step_s: int = 10) -> None:
    """Past readings, so that the charts and the reports have something to show."""
    moment = now - hours * 3600
    events_before = 0
    while moment < now:
        for message in messages(moment, now, noise):
            station.service.telemetry(message, moment)
        station.service.tick(moment)
        station.service.pending.clear()
        if len(station.service.events) > events_before:
            station.keep(station.service.events, moment)
            station.service.events.clear()
        moment += step_s
    station.keep([], now)
