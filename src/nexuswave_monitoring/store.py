"""NEXUSWAVE-MONITORING - the alarm events kept in a file, with a limit by number and by age.

One JSON object per line. The file is only appended to until it holds twice the limit, then rewritten in one step.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict
from pathlib import Path

from nexuswave_monitoring.alarms import Event

KINDS = ("raised", "acknowledged", "cleared")


def _number(value: object) -> bool:
    return value is None or (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value))


def _parse(line: str) -> Event | None:
    try:
        event = Event(**json.loads(line))
    except (ValueError, TypeError):
        return None
    valid = (isinstance(event.node_id, str) and isinstance(event.metric, str) and event.kind in KINDS
             and _number(event.value) and _number(event.at))
    return event if valid else None


class EventStore:
    def __init__(self, path: str | Path, max_events: int = 1000, max_age_s: float | None = None) -> None:
        if max_events < 1 or (max_age_s is not None and not max_age_s > 0):
            raise ValueError("the limits of the store must be positive")
        self.path = Path(path)
        self.max_events = max_events
        self.max_age_s = max_age_s
        self.skipped = 0  # lines that could not be read, for example one cut by a power loss
        self._lines = 0
        self._torn = False
        if self.path.is_file():
            text = self.path.read_text(encoding="utf-8", errors="replace")
            self._lines = len(text.splitlines())
            self._torn = bool(text) and not text.endswith("\n")

    def load(self, now: float | None = None) -> list[Event]:
        """The events still inside the limits, oldest first. Without `now` nothing is dropped by age."""
        if not self.path.is_file():
            return []
        events = []
        self.skipped = 0
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            event = _parse(line)
            if event is None:
                self.skipped += 1
            else:
                events.append(event)
        if now is not None and self.max_age_s is not None:
            events = [event for event in events if event.at is None or now - event.at <= self.max_age_s]
        return events[-self.max_events:]

    def append(self, event: Event, now: float | None = None) -> None:
        if _parse(json.dumps(asdict(event))) is None:
            raise ValueError(f"not an event that can be kept: {event!r}")
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            # A cut last line stays alone, so that it does not spoil this one.
            stream.write(("\n" if self._torn else "") + json.dumps(asdict(event)) + "\n")
        self._torn = False
        self._lines += 1
        if self._lines > 2 * self.max_events:
            self.compact(now)

    def compact(self, now: float | None = None) -> None:
        """Rewrites the file with only the events inside the limits."""
        events = self.load(now)
        temporary = self.path.with_name(self.path.name + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            stream.writelines(json.dumps(asdict(event)) + "\n" for event in events)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)
        self._lines = len(events)
        self._torn = False
