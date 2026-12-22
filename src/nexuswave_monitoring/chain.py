"""NEXUSWAVE-MONITORING - alarm rules over the status of a signal chain and over thresholds.

The thresholds and the severity of every status are read from a configuration file.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nexuswave_monitoring.alarms import AlarmEngine, Event, Rule

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "monitoring.json"
CHAIN_METRIC = "chain_stage_severity"


@dataclass(frozen=True)
class Config:
    rules: list[Rule]
    severity: dict[str, int]
    raise_above: int
    history_size: int


def parse_config(data: dict[str, Any]) -> Config:
    chain = data["chain"]
    severity = {str(name): int(value) for name, value in chain["status_severity"].items()}
    rules = [
        Rule(item["metric"], item.get("low"), item.get("high"), float(item.get("hysteresis", 0.0)))
        for item in data["rules"]
    ]
    for rule in rules:
        if rule.low is None and rule.high is None:
            raise ValueError(f"rule {rule.metric!r} has no limit")
        if rule.hysteresis < 0:
            raise ValueError(f"rule {rule.metric!r} has a negative hysteresis")
        if rule.metric == CHAIN_METRIC:
            raise ValueError(f"metric {CHAIN_METRIC!r} is reserved")
    return Config(rules, severity, int(chain["raise_above"]), int(chain.get("history_size", 1000)))


def load_config(path: Path = CONFIG_FILE) -> Config:
    return parse_config(json.loads(path.read_text(encoding="utf-8")))


class ChainMonitor:
    """Feeds the alarm engine with chain_status messages and with plain readings."""

    def __init__(self, config: Config) -> None:
        self.config = config
        rules = [*config.rules, Rule(CHAIN_METRIC, high=float(config.raise_above))]
        self.engine = AlarmEngine(rules, config.history_size)

    def ingest_chain(self, message: dict[str, Any]) -> list[Event]:
        """One event per stage whose alarm changes; the node of the alarm is `<chain>/<node>`."""
        chain_id = message["chain_id"]
        # All-or-nothing: validate every stage first, then apply; undo if applying fails anyway.
        updates = []
        for stage in message["stages"]:
            status = stage["status"]
            if status not in self.config.severity:
                raise ValueError(f"unknown status {status!r}")
            updates.append((f"{chain_id}/{stage['node_id']}", float(self.config.severity[status])))
        saved_active = dict(self.engine.active)
        saved_history = list(self.engine.history)
        events = []
        try:
            for node, severity in updates:
                event = self.engine.update(node, CHAIN_METRIC, severity)
                if event:
                    events.append(event)
        except BaseException:
            self.engine.active.clear()
            self.engine.active.update(saved_active)
            self.engine.history.clear()
            self.engine.history.extend(saved_history)
            raise
        return events

    def ingest_reading(self, node_id: str, metric: str, value: float) -> Event | None:
        if metric == CHAIN_METRIC:
            raise ValueError(f"metric {CHAIN_METRIC!r} is reserved")
        return self.engine.update(node_id, metric, value)

    def active_alarms(self) -> list[tuple[str, str, bool]]:
        """(node, metric, acknowledged), sorted."""
        return sorted((node, metric, acked) for (node, metric), acked in self.engine.active.items())
