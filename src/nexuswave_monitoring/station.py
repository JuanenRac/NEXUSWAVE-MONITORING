"""NEXUSWAVE-MONITORING - the service with its history and its settings, shared by the reading loop and the web page.

Every access goes through `lock`: the loop and the threads of the web page use it.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import sqlite3
import sys
import threading
from pathlib import Path
from typing import Any

from nexuswave_monitoring.alarms import Event
from nexuswave_monitoring.history import History, HistoryConfig
from nexuswave_monitoring.scheduled import Scheduled
from nexuswave_monitoring.service import ABSOLUTE, MonitorService
from nexuswave_monitoring.settings import Settings

HISTORY_NAME = "history.sqlite"
SETTINGS_NAME = "settings.json"


def outside(metrics: dict[str, float], limits: list[dict[str, Any]]) -> list[str]:
    """The readings that are beyond a limit that is on. The alarm may still be waiting for its delay."""
    found = set()
    for row in limits:
        value = metrics.get(row["metric"])
        if value is None:
            continue
        value = abs(value) if row["metric"] in ABSOLUTE else value
        if value < row["value"] if row["side"] == "below" else value > row["value"]:
            found.add(row["metric"])
    return sorted(found)


class Station:
    def __init__(self, base: dict[str, Any], config: HistoryConfig, data: Path | None = None,
                 simulated: bool = False) -> None:
        """`data`: the folder of the history and of the changed settings; None keeps both in memory."""
        self.lock = threading.RLock()
        self.settings = Settings(base, config, None if data is None else data / SETTINGS_NAME)
        self.service = MonitorService(self.settings.config, simulated)
        try:
            self.history = History(None if data is None else data / HISTORY_NAME, config)
        except (OSError, sqlite3.Error) as error:  # a history that cannot be opened must not stop the alarms
            print(f"the history cannot be opened, it is kept in memory only: {error}", file=sys.stderr, flush=True)
            self.history = History(None, config)
        if self.history.set_aside is not None:
            print(f"the history file was damaged and was moved to {self.history.set_aside.name}", file=sys.stderr, flush=True)
        self.history.retention_hours = self.settings.retention_hours
        self.history.summary_days = self.settings.summary_days
        self.service.observer = self._reading
        self.service.silenced = self.settings.silenced
        self._failing = False
        self.reports = Scheduled(self.service, self.history, data)

    def _safely(self, work, *arguments) -> None:
        """A disk that fails must not stop the alarms: it is said once."""
        try:
            work(*arguments)
            self._failing = False
        except sqlite3.Error as error:
            if not self._failing:
                print(f"the history cannot be written: {error}", file=sys.stderr, flush=True)
            self._failing = True

    def _reading(self, node_id: str, metric: str, value: float, simulated: bool, now: float) -> None:
        self._safely(self.history.add, node_id, metric, value, simulated, now)

    def keep(self, events: list[Event], now: float) -> None:
        """Takes the changes of the alarms into the history, writes it and drops what is too old."""
        for event in events:
            node, code, at = event.node_id, event.metric, now if event.at is None else event.at
            if event.kind not in ("raised", "cleared"):
                continue
            self._safely(self.history.alarm, node, code, self.service.severity(code), event.kind == "raised", at,
                         event.value, self.service.is_simulated(node), self.settings.silenced(node, code, at))
        self._safely(self.history.commit)
        self._safely(self.history.prune, now)

    def run_schedules(self, now: float) -> None:
        """Writes the scheduled reports that are due; their alarms go out with the next messages."""
        self._safely(self.reports.tick, now)

    def change_settings(self, data: object, now: float) -> None:
        self.settings.change(data)
        self.service.set_config(self.settings.config, now)
        self.history.retention_hours = self.settings.retention_hours
        self.history.summary_days = self.settings.summary_days
        self._safely(self.history.prune, now, True)

    def status(self, now: float) -> dict[str, Any]:
        service = self.service
        self.settings.drop_expired(now)
        limits = [row for row in self.settings.table() if row["enabled"]]
        nodes = [{
            "node_id": node, "last_s": last, "lost": node in service.lost, "simulated": service.is_simulated(node),
            "metrics": service.latest.get(node, {}), "outside": outside(service.latest.get(node, {}), limits),
        } for node, last in sorted(service.seen.items())]
        active = [{
            "node_id": node, "code": code, "severity": service.severity(code),
            "message": service.messages.get((node, code), ""), "since_s": service.report.open.get((node, code)),
            "silenced": self.settings.silenced(node, code, now), "simulated": service.is_simulated(node),
        } for node, code in sorted(service.active())]
        return {
            "now_s": now, "nodes": nodes, "active": active, "silences": self.settings.silences,
            "simulated": service.all_simulated or bool(service.simulated), "pending": len(service.pending),
            "rejected": service.rejected, "retention_hours": self.settings.retention_hours,
            "summary_days": self.settings.summary_days,
        }

    def close(self) -> None:
        with self.lock:
            self._safely(self.history.close)
