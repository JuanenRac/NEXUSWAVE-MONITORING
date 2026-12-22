"""NEXUSWAVE-MONITORING - alarm rules and their life cycle.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    metric: str
    low: float | None = None
    high: float | None = None
    hysteresis: float = 0.0

    def breached(self, value: float, active: bool = False) -> bool:
        """Whether the value is out of limits; an active alarm needs `hysteresis` of margin to clear."""
        margin = self.hysteresis if active else 0.0
        return (self.low is not None and value < self.low + margin) or (
            self.high is not None and value > self.high - margin
        )


@dataclass(frozen=True)
class Event:
    node_id: str
    metric: str
    kind: str  # raised, acknowledged or cleared
    value: float | None = None


class AlarmEngine:
    def __init__(self, rules: list[Rule], history_size: int = 1000) -> None:
        self.rules = {rule.metric: rule for rule in rules}
        self.active: dict[tuple[str, str], bool] = {}  # value: acknowledged
        self.history: deque[Event] = deque(maxlen=history_size)

    def _record(self, event: Event) -> Event:
        self.history.append(event)
        return event

    def update(self, node_id: str, metric: str, value: float) -> Event | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"reading of {metric!r} on {node_id!r} is not a finite number: {value!r}")
        rule = self.rules.get(metric)
        if rule is None:
            return None
        key = (node_id, metric)
        breached = rule.breached(value, key in self.active)
        if breached and key not in self.active:
            self.active[key] = False
            return self._record(Event(node_id, metric, "raised", value))
        if not breached and key in self.active:
            del self.active[key]
            return self._record(Event(node_id, metric, "cleared", value))
        return None

    def acknowledge(self, node_id: str, metric: str) -> Event | None:
        key = (node_id, metric)
        if key not in self.active or self.active[key]:
            return None
        self.active[key] = True
        return self._record(Event(node_id, metric, "acknowledged"))
