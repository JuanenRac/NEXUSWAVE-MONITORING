"""NEXUSWAVE-MONITORING - history of the readings and of the alarms, and the daily and monthly reports.

One SQLite file (of the standard library). A point keeps the lowest, the mean and the highest reading of one step and is
kept for the retention; a summary per day, node and metric is kept longer, for the reports. Days are days of UTC.
Every row says whether it comes from simulated readings.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "history.json"
MIN_RETENTION_H, MAX_RETENTION_H = 24, 8760
MIN_SUMMARY_DAYS, MAX_SUMMARY_DAYS = 31, 3660
MAX_SERIES = 256
MAX_LOG = 20_000
MAX_CHART_POINTS = 600
NODE_ID = re.compile(r"[a-z0-9][a-z0-9/-]{0,126}")
METRIC = re.compile(r"[a-z][a-z0-9_]{0,63}")
CSV_COLUMNS = ("type", "period", "node_id", "name", "count", "min", "mean", "max", "raised", "active_s", "simulated")

SCHEMA = """
CREATE TABLE IF NOT EXISTS points (node TEXT, metric TEXT, t INTEGER, n INTEGER, mn REAL, mx REAL, sm REAL, sim INTEGER,
  PRIMARY KEY (node, metric, t));
CREATE INDEX IF NOT EXISTS points_t ON points (t);
CREATE TABLE IF NOT EXISTS days (day TEXT, node TEXT, metric TEXT, n INTEGER, mn REAL, mx REAL, sm REAL, sim INTEGER,
  PRIMARY KEY (day, node, metric));
CREATE TABLE IF NOT EXISTS alarms (id INTEGER PRIMARY KEY, node TEXT, code TEXT, severity TEXT, began REAL, ended REAL,
  value REAL, sim INTEGER, silenced INTEGER);
CREATE INDEX IF NOT EXISTS alarms_open ON alarms (node, code, ended);
"""


@dataclass(frozen=True)
class HistoryConfig:
    retention_hours: int = 24
    step_s: int = 10
    summary_days: int = 400
    max_points: int = 5_000_000


RANGES = {
    "retention_hours": (MIN_RETENTION_H, MAX_RETENTION_H),
    "step_s": (1, 600),
    "summary_days": (MIN_SUMMARY_DAYS, MAX_SUMMARY_DAYS),
    "max_points": (10_000, 50_000_000),
}


def whole_setting(name: str, value: object) -> int:
    low, high = RANGES[name]
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}: {value!r}")
    return value


def load_history_config(path: Path = CONFIG_FILE) -> HistoryConfig:
    if path == CONFIG_FILE and not path.is_file():  # an installed wheel carries no settings
        return HistoryConfig()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != set(RANGES):
        raise ValueError("the history configuration has exactly " + ", ".join(RANGES))
    return HistoryConfig(**{name: whole_setting(name, data[name]) for name in RANGES})


def day_of(moment: float) -> str:
    return datetime.fromtimestamp(moment, UTC).date().isoformat()


def period_of(period: str, text: str) -> tuple[date, date]:
    """First day and the day after the last one of a `day` (YYYY-MM-DD), the `week` (Monday to Sunday) of a day, or a
    `month` (YYYY-MM)."""
    if period == "day" and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        first = date.fromisoformat(text)
        after = first + timedelta(days=1)
    elif period == "week" and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        day = date.fromisoformat(text)
        first = day - timedelta(days=day.weekday())
        after = first + timedelta(days=7)
    elif period == "month" and re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
        first = date.fromisoformat(text + "-01")
        after = (first + timedelta(days=32)).replace(day=1)
    else:
        raise ValueError("a report is of a day or a week (YYYY-MM-DD) or of a month (YYYY-MM)")
    if not 2000 <= first.year <= 9000:
        raise ValueError("the year of the report is out of range")
    return first, after


def previous_date(period: str, first: date) -> str:
    """The date of the period before the one that starts on `first`."""
    if period == "month":
        return (first - timedelta(days=1)).strftime("%Y-%m")
    return (first - timedelta(days=1 if period == "day" else 7)).isoformat()


def _seconds(day: date) -> float:
    return datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()


class History:
    """Not thread safe by itself: the caller holds its own lock."""

    def __init__(self, path: Path | None, config: HistoryConfig) -> None:
        self.config = config
        self.retention_hours = config.retention_hours
        self.summary_days = config.summary_days
        self.set_aside: Path | None = None  # a damaged file that was moved away at the start
        try:
            self.db = self._open(path)
        except sqlite3.OperationalError:  # locked, no permission, disk full: the file is not to blame
            raise
        except sqlite3.DatabaseError:
            if path is None:
                raise
            self.set_aside = path.with_name(path.name + ".broken")
            path.replace(self.set_aside)
            self.db = self._open(path)
        # Alarms left open by the last run: their end is not known, so they end with the last reading that was kept.
        last = self.db.execute("SELECT max(t) FROM points").fetchone()[0]
        self.db.execute("UPDATE alarms SET ended = max(began, ?) WHERE ended IS NULL", (last or 0,))
        self.db.commit()
        self.series = {(node, metric) for node, metric in self.db.execute("SELECT DISTINCT node, metric FROM days")}
        self.pruned = 0.0

    @staticmethod
    def _open(path: Path | None) -> sqlite3.Connection:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(":memory:" if path is None else path, check_same_thread=False)
        try:
            if path is not None:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(SCHEMA)
        except sqlite3.DatabaseError:
            db.close()
            raise
        return db

    def add(self, node: str, metric: str, value: float, simulated: bool, now: float) -> None:
        if NODE_ID.fullmatch(node) is None or METRIC.fullmatch(metric) is None or not 0 <= now < 4e11:
            return
        if not math.isfinite(value) or abs(value) > 1e15:
            return
        if (node, metric) not in self.series:
            if len(self.series) >= MAX_SERIES:
                return
            self.series.add((node, metric))
        step = self.config.step_s
        values = (node, metric, int(now // step) * step, value, value, value, int(simulated))
        merge = "n = n + 1, mn = min(mn, excluded.mn), mx = max(mx, excluded.mx), sm = sm + excluded.sm, sim = max(sim, excluded.sim)"
        self.db.execute(f"INSERT INTO points VALUES (?, ?, ?, 1, ?, ?, ?, ?) ON CONFLICT (node, metric, t) DO UPDATE SET {merge}",
                        values)
        self.db.execute(f"INSERT INTO days VALUES (?, ?, ?, 1, ?, ?, ?, ?) ON CONFLICT (day, node, metric) DO UPDATE SET {merge}",
                        (day_of(now), node, metric, value, value, value, int(simulated)))

    def alarm(self, node: str, code: str, severity: str, active: bool, now: float, value: float | None = None,
              simulated: bool = False, silenced: bool = False) -> None:
        found = self.db.execute("SELECT id FROM alarms WHERE node = ? AND code = ? AND ended IS NULL", (node, code)).fetchone()
        if active and found is None:
            self.db.execute("INSERT INTO alarms (node, code, severity, began, value, sim, silenced) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (node, code, severity, now, value, int(simulated), int(silenced)))
        elif not active and found is not None:
            self.db.execute("UPDATE alarms SET ended = ? WHERE id = ?", (now, found[0]))

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    def prune(self, now: float, force: bool = False) -> None:
        """Drops what is older than the retention, at most once a minute unless forced."""
        if not force and now - self.pruned < 60:
            return
        self.pruned = now
        self.db.execute("DELETE FROM points WHERE t < ?", (now - self.retention_hours * 3600,))
        excess = self.db.execute("SELECT count(*) FROM points").fetchone()[0] - self.config.max_points
        if excess > 0:
            self.db.execute("DELETE FROM points WHERE rowid IN (SELECT rowid FROM points ORDER BY t LIMIT ?)", (excess,))
        oldest = now - self.summary_days * 86400
        self.db.execute("DELETE FROM days WHERE day < ?", (day_of(max(0.0, oldest)),))
        self.db.execute("DELETE FROM alarms WHERE ended IS NOT NULL AND ended < ?", (oldest,))
        self.db.execute("DELETE FROM alarms WHERE id <= (SELECT max(id) FROM alarms) - ?", (MAX_LOG,))
        self.series = {(node, metric) for node, metric in self.db.execute("SELECT DISTINCT node, metric FROM days")}
        self.db.commit()

    def index(self) -> list[dict[str, str]]:
        return [{"node_id": node, "metric": metric} for node, metric in sorted(self.series)]

    def query(self, node: str, metric: str, hours: float, now: float) -> dict[str, Any]:
        start = now - min(hours, self.retention_hours) * 3600
        step = self.config.step_s
        group = max(1, math.ceil((now - start) / (MAX_CHART_POINTS - 1) / step)) * step
        rows = self.db.execute(
            "SELECT (t / ?) * ? AS g, min(mn), max(mx), sum(sm), sum(n), max(sim) FROM points "
            "WHERE node = ? AND metric = ? AND t > ? AND t <= ? GROUP BY g ORDER BY g",
            (group, group, node, metric, start - step, now)).fetchall()
        return {
            "node_id": node, "metric": metric, "from_s": start, "to_s": now, "step_s": group,
            "points": [{"t": t, "min": low, "max": high, "mean": total / count, "count": count, "simulated": bool(sim)}
                       for t, low, high, total, count, sim in rows],
        }

    def log(self, limit: int = 200, node: str = "", severity: str = "") -> list[dict[str, Any]]:
        """The newest alarms, of one node and one severity when they are given."""
        rows = self.db.execute("SELECT node, code, severity, began, ended, value, sim, silenced FROM alarms "
                               "WHERE (? = '' OR node = ?) AND (? = '' OR severity = ?) ORDER BY began DESC, id DESC LIMIT ?",
                               (node, node, severity, severity, limit)).fetchall()
        return [{"node_id": node, "code": code, "severity": severity, "began_s": began, "ended_s": ended, "value": value,
                 "simulated": bool(sim), "silenced": bool(silenced)}
                for node, code, severity, began, ended, value, sim, silenced in rows]

    def alarm_spans(self, start: float, end: float) -> list[tuple[Any, ...]]:
        """(node, code, severity, began, ended, simulated) of the alarms that were active between start and end."""
        return self.db.execute("SELECT node, code, severity, began, ended, sim FROM alarms "
                               "WHERE began < ? AND (ended IS NULL OR ended > ?)", (end, start)).fetchall()

    def report(self, period: str, text: str, now: float) -> dict[str, Any]:
        first, after = period_of(period, text)
        start, end = _seconds(first), min(_seconds(after), max(now, _seconds(first)))
        days = self.db.execute("SELECT day, node, metric, n, mn, mx, sm, sim FROM days WHERE day >= ? AND day < ? "
                               "ORDER BY node, metric, day", (first.isoformat(), after.isoformat())).fetchall()
        totals: dict[tuple[str, str], list[Any]] = {}
        daily = []
        for day, node, metric, count, low, high, total, sim in days:
            daily.append({"day": day, "node_id": node, "metric": metric, "count": count, "min": low,
                          "mean": round(total / count, 4), "max": high, "simulated": bool(sim)})
            entry = totals.get((node, metric))
            if entry is None:
                totals[node, metric] = [count, low, high, total, bool(sim)]
            else:
                totals[node, metric] = [entry[0] + count, min(entry[1], low), max(entry[2], high), entry[3] + total,
                                        entry[4] or bool(sim)]
        alarms: dict[tuple[str, str], dict[str, Any]] = {}
        rows = self.db.execute("SELECT node, code, severity, began, ended, sim, silenced FROM alarms "
                               "WHERE began < ? AND (ended IS NULL OR ended > ?) ORDER BY node, code, began",
                               (end, start))
        for node, code, severity, began, ended, sim, silenced in rows:
            entry = alarms.setdefault((node, code), {"node_id": node, "code": code, "severity": severity, "raised": 0,
                                                     "active_s": 0.0, "silenced": 0, "simulated": False})
            entry["raised"] += began >= start
            entry["silenced"] += silenced
            entry["active_s"] = round(entry["active_s"] + max(0.0, min(end if ended is None else ended, end) - max(began, start)), 1)
            entry["simulated"] = entry["simulated"] or bool(sim)
        readings = [{"node_id": node, "metric": metric, "count": count, "min": low, "mean": round(total / count, 4),
                     "max": high, "simulated": sim}
                    for (node, metric), (count, low, high, total, sim) in sorted(totals.items())]
        return {
            "period": period, "date": first.isoformat() if period == "week" else text, "time_zone": "UTC", "from_s": start, "to_s": end,
            "complete": now >= _seconds(after),
            "simulated": any(item["simulated"] for item in [*readings, *alarms.values()]),
            "readings": readings, "alarms": list(alarms.values()), "days": daily if period != "day" else [],
        }


def report_csv(report: dict[str, Any]) -> str:
    """One table: a row per reading of the period, per alarm and, in a monthly report, per day and reading."""
    out = io.StringIO()
    writer = csv.DictWriter(out, CSV_COLUMNS, restval="", extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    for item in report["readings"]:
        writer.writerow({**item, "type": "reading", "period": report["date"], "name": item["metric"]})
    for item in report["alarms"]:
        writer.writerow({**item, "type": "alarm", "period": report["date"], "name": item["code"]})
    for item in report["days"]:
        writer.writerow({**item, "type": "day", "period": item["day"], "name": item["metric"]})
    return out.getvalue()
