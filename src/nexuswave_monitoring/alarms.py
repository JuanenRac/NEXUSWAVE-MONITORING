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
    raise_after_s: float = 0.0  # the value must stay out of limits this long before the alarm is raised
    clear_after_s: float = 0.0  # and back inside them this long before it clears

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
    at: float | None = None  # time of the reading, when the caller gave one


class AlarmEngine:
    def __init__(self, rules: list[Rule], history_size: int = 1000) -> None:
        self.rules = {rule.metric: rule for rule in rules}
        self.active: dict[tuple[str, str], bool] = {}  # value: acknowledged
        self.history: deque[Event] = deque(maxlen=history_size)
        self.pending: dict[tuple[str, str], float] = {}  # since when a change of state is waiting

    def _record(self, event: Event) -> Event:
        self.history.append(event)
        return event

    def update(self, node_id: str, metric: str, value: float, now: float | None = None) -> Event | None:
        """Takes one reading. `now`, in seconds, is needed by rules with a delay; the caller is the clock."""
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"reading of {metric!r} on {node_id!r} is not a finite number: {value!r}")
        if now is not None and not math.isfinite(now):
            raise ValueError(f"time is not a finite number: {now!r}")
        rule = self.rules.get(metric)
        if rule is None:
            return None
        key = (node_id, metric)
        active = key in self.active
        delay = rule.clear_after_s if active else rule.raise_after_s
        if (rule.raise_after_s or rule.clear_after_s) and now is None:
            raise ValueError(f"the rule of {metric!r} has a delay: the time of the reading is needed")
        if rule.breached(value, active) == active:
            self.pending.pop(key, None)  # nothing changes, and a change that was waiting starts over
            return None
        if delay:
            since = self.pending.setdefault(key, now)
            if now - since < delay:
                return None
        self.pending.pop(key, None)
        if active:
            del self.active[key]
            return self._record(Event(node_id, metric, "cleared", value, now))
        self.active[key] = False
        return self._record(Event(node_id, metric, "raised", value, now))

    def acknowledge(self, node_id: str, metric: str) -> Event | None:
        key = (node_id, metric)
        if key not in self.active or self.active[key]:
            return None
        self.active[key] = True
        return self._record(Event(node_id, metric, "acknowledged"))
