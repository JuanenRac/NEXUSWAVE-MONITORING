"""NEXUSWAVE-MONITORING - alarm rules over the status of a signal chain and over thresholds.

The thresholds and the severity of every status are read from a configuration file.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import json
import math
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


def _limit(rule: dict[str, Any], key: str) -> float | None:
    """A limit is absent or a finite number (not a boolean, not text)."""
    value = rule.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"rule {rule['metric']!r} has a {key} limit that is not a finite number: {value!r}")
    return value


def _hysteresis(rule: dict[str, Any]) -> float:
    value = rule.get("hysteresis", 0.0)
    if isinstance(value, bool):
        raise ValueError(f"rule {rule['metric']!r} has a hysteresis that is a boolean")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"rule {rule['metric']!r} has a hysteresis that is not finite")
    return value


def _delay(rule: dict[str, Any], key: str) -> float:
    """A delay is absent (none) or a finite number of seconds that is not negative."""
    value = rule.get(key, 0.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"rule {rule['metric']!r} has a {key} that is not a positive number of seconds: {value!r}")
    return float(value)


RULE_KEYS = {"metric", "low", "high", "hysteresis", "raise_after_s", "clear_after_s"}


def _whole(value: Any, what: str, minimum: int) -> int:
    # Text of digits and whole floats are converted, as before; booleans and fractions are not numbers of this kind.
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    elif isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{what} must be a whole number from {minimum}: {value!r}")
    return value


def _known(data: Any, keys: set[str], what: str) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"{what} must be a JSON object")
    unknown = sorted(set(data) - keys)
    if unknown:
        raise ValueError(f"unknown setting in {what}: " + ", ".join(unknown))


def parse_config(data: dict[str, Any]) -> Config:
    _known(data, {"rules", "chain"}, "the configuration")
    chain = data["chain"]
    _known(chain, {"status_severity", "raise_above", "history_size"}, "chain")
    for item in data["rules"]:
        _known(item, RULE_KEYS, "a rule")
    metrics = [item["metric"] for item in data["rules"]]
    repeated = sorted({metric for metric in metrics if metrics.count(metric) > 1})
    if repeated:
        raise ValueError("more than one rule for: " + ", ".join(repeated))  # the last one used to win in silence
    severity = {str(name): _whole(value, f"severity of {name!r}", 0) for name, value in chain["status_severity"].items()}
    rules = [
        Rule(item["metric"], _limit(item, "low"), _limit(item, "high"), _hysteresis(item),
             _delay(item, "raise_after_s"), _delay(item, "clear_after_s"))
        for item in data["rules"]
    ]
    for rule in rules:
        if rule.low is None and rule.high is None:
            raise ValueError(f"rule {rule.metric!r} has no limit")
        if rule.hysteresis < 0:
            raise ValueError(f"rule {rule.metric!r} has a negative hysteresis")
        if rule.metric == CHAIN_METRIC:
            raise ValueError(f"metric {CHAIN_METRIC!r} is reserved")
    raise_above = _whole(chain["raise_above"], "raise_above", 0)
    return Config(rules, severity, raise_above, _whole(chain.get("history_size", 1000), "history_size", 1))


def load_config(path: Path = CONFIG_FILE) -> Config:
    return parse_config(json.loads(path.read_text(encoding="utf-8")))


class ChainMonitor:
    """Feeds the alarm engine with chain_status messages and with plain readings."""

    def __init__(self, config: Config) -> None:
        self.config = config
        rules = [*config.rules, Rule(CHAIN_METRIC, high=float(config.raise_above))]
        self.engine = AlarmEngine(rules, config.history_size)

    def ingest_chain(self, message: dict[str, Any], now: float | None = None) -> list[Event]:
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
        clock = () if now is None else (now,)
        try:
            for node, severity in updates:
                event = self.engine.update(node, CHAIN_METRIC, severity, *clock)
                if event:
                    events.append(event)
        except BaseException:
            self.engine.active.clear()
            self.engine.active.update(saved_active)
            self.engine.history.clear()
            self.engine.history.extend(saved_history)
            raise
        return events

    def ingest_reading(self, node_id: str, metric: str, value: float, now: float | None = None) -> Event | None:
        if metric == CHAIN_METRIC:
            raise ValueError(f"metric {CHAIN_METRIC!r} is reserved")
        return self.engine.update(node_id, metric, value, now)

    def active_alarms(self) -> list[tuple[str, str, bool]]:
        """(node, metric, acknowledged), sorted."""
        return sorted((node, metric, acked) for (node, metric), acked in self.engine.active.items())
