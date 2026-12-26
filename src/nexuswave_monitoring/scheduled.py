"""NEXUSWAVE-MONITORING - stations, scheduled reports and their notices.

A schedule writes the report, or the comparison of the stations, of each day, week or month that has ended (UTC) into the
folder `reports` of the data folder, and says so in a notice. It can raise an alarm when a station had a critical alarm
for longer than a limit, or when a report could not be written. Everything is off until someone turns it on.

Kept in `reports.json` of the data folder, apart from `settings.json`. Not thread safe: the caller holds its own lock.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from nexuswave_monitoring import compare, export
from nexuswave_monitoring.history import History, period_of
from nexuswave_monitoring.service import NODE_ID, NOTICE_CODES, MonitorService

STATE_NAME = "reports.json"
FOLDER_NAME = "reports"
ATTENTION_CODE, FAILED_CODE = NOTICE_CODES
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
FILE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}_[0-9]{4}-[0-9]{2}(-[0-9]{2})?\.(pdf|csv|json)")
MAX_STATIONS, MAX_NODES_OF_STATION, MAX_SCHEDULES, MAX_NOTICES, MAX_KEEP = 64, 64, 20, 100, 400
RETRY_S, LOOK_EVERY_S = 900, 30
SWITCHES = {"enabled": False, "comparison": True, "export": True, "notify_server": True, "send_server": True}
# The files of one report that go to the server: its limit for a whole request is 1 MiB.
MAX_SENT_BYTES, MAX_OUTBOX = 700_000, 20
# Subject word and line for stations over the limit, in the language of the schedule.
SENT_TEXTS = {
    "en": ("Report", "Critical alarms over the limit"), "es": ("Informe", "Alarmas críticas por encima del límite"),
    "de": ("Bericht", "Kritische Alarme über dem Grenzwert"), "fr": ("Rapport", "Alarmes critiques au-delà de la limite"),
    "it": ("Rapporto", "Allarmi critici oltre il limite"), "ja": ("レポート", "重大アラームが上限を超えました"),
    "zh": ("报告", "严重告警超过限值"), "pt": ("Relatório", "Alarmes críticos acima do limite"),
}
SCHEDULE_DEFAULTS = {"enabled": True, "period": "day", "content": "report", "station": "", "formats": ["pdf"],
                     "hour_utc": 6, "language": "en", "notify": True, "critical_minutes": 0, "keep": 30}
CONTENTS = ("report", "comparison")
PERIODS = ("day", "week", "month")


def _whole(name: str, value: object, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}")
    return value


def _station(data: object) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) != {"id", "name", "nodes"}:
        raise ValueError("a station has id, name and nodes")
    identifier, name, nodes = data["id"], data["name"], data["nodes"]
    if not isinstance(identifier, str) or ID.fullmatch(identifier) is None:
        raise ValueError("the id of a station has small letters, digits and hyphens")
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 64 or not name.isprintable():
        raise ValueError("a station needs a name of at most 64 characters")
    if (not isinstance(nodes, list) or not 0 < len(nodes) <= MAX_NODES_OF_STATION
            or not all(isinstance(node, str) and NODE_ID.fullmatch(node) for node in nodes)):
        raise ValueError(f"a station has from 1 to {MAX_NODES_OF_STATION} nodes, by their ids")
    return {"id": identifier, "name": name.strip(), "nodes": sorted(set(nodes))}


def _schedule(data: object, stations: set[str]) -> dict[str, Any]:
    if not isinstance(data, dict) or "id" not in data or set(data) - {"id", *SCHEDULE_DEFAULTS}:
        raise ValueError("a schedule has id and optionally " + ", ".join(SCHEDULE_DEFAULTS))
    item = {"id": data["id"], **{key: data.get(key, default) for key, default in SCHEDULE_DEFAULTS.items()}}
    if not isinstance(item["id"], str) or ID.fullmatch(item["id"]) is None:
        raise ValueError("the id of a schedule has small letters, digits and hyphens")
    for key in ("enabled", "notify"):
        if not isinstance(item[key], bool):
            raise ValueError(f"{key} is true or false")
    for key, allowed in (("period", PERIODS), ("content", CONTENTS), ("language", export.LANGUAGES)):
        if item[key] not in allowed:
            raise ValueError(f"{key} is one of " + ", ".join(allowed))
    if item["station"] != "" and (item["station"] not in stations or item["content"] != "report"):
        raise ValueError("station is empty, or the station of a schedule of a report")
    formats = item["formats"]
    if not isinstance(formats, list) or not formats or not all(name in export.FORMATS for name in formats):
        raise ValueError("formats is a list of " + ", ".join(export.FORMATS))
    item["formats"] = [name for name in export.FORMATS if name in formats]
    _whole("hour_utc", item["hour_utc"], 0, 23)
    _whole("critical_minutes", item["critical_minutes"], 0, 44_640)
    _whole("keep", item["keep"], 1, MAX_KEEP)
    return item


def parse_config(data: object) -> dict[str, Any]:
    """The switches, the stations and the schedules, or a ValueError. What is left out keeps its shipped value."""
    if not isinstance(data, dict) or set(data) - {*SWITCHES, "stations", "schedules"}:
        raise ValueError("the settings of the reports are " + ", ".join([*SWITCHES, "stations", "schedules"]))
    config: dict[str, Any] = {key: data.get(key, default) for key, default in SWITCHES.items()}
    for key in SWITCHES:
        if not isinstance(config[key], bool):
            raise ValueError(f"{key} is true or false")
    for key, limit in (("stations", MAX_STATIONS), ("schedules", MAX_SCHEDULES)):
        if not isinstance(data.get(key, []), list) or len(data.get(key, [])) > limit:
            raise ValueError(f"{key} is a list of at most {limit}")
    config["stations"] = [_station(item) for item in data.get("stations", [])]
    ids = {item["id"] for item in config["stations"]}
    config["schedules"] = [_schedule(item, ids) for item in data.get("schedules", [])]
    for key in ("stations", "schedules"):
        if len({item["id"] for item in config[key]}) != len(config[key]):
            raise ValueError(f"two {key} have the same id")
    return config


def last_ended(period: str, hour_utc: int, now: float) -> str:
    """The date of the newest period that had ended `hour_utc` hours ago, as `period_of` takes it."""
    day = datetime.fromtimestamp(max(0.0, now - hour_utc * 3600), UTC).date()
    if period == "day":
        return (day - timedelta(days=1)).isoformat()
    if period == "week":
        return (day - timedelta(days=day.weekday() + 7)).isoformat()
    return (day.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


class Scheduled:
    def __init__(self, service: MonitorService, history: History, data: Path | None) -> None:
        """`data`: the data folder; None keeps the settings in memory and writes no report."""
        self.service, self.history, self.data = service, history, data
        self.config = parse_config({})
        self.done: dict[str, str] = {}
        self.notices: list[dict[str, Any]] = []
        self.raised: dict[str, list[str]] = {}  # "node code": [node, code, message]
        self.retry: dict[str, float] = {}
        self.outbox: list[dict[str, Any]] = []  # reports that wait to be offered to the server
        self.looked = 0.0
        self._load()
        for node, code, message in self.raised.values():
            service.remember_notice(node, code, message)

    def _load(self) -> None:
        if self.data is None or not (self.data / STATE_NAME).is_file():
            return
        try:
            saved = json.loads((self.data / STATE_NAME).read_text(encoding="utf-8"))
            config = parse_config(saved["config"])
            done = {str(key): str(value) for key, value in saved["done"].items()}
            notices = [item for item in saved["notices"] if isinstance(item, dict)][-MAX_NOTICES:]
            raised = {key: [str(part) for part in value] for key, value in saved["raised"].items() if len(value) == 3}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            # A file that cannot be read must not stop the alarms: the reports stay off and it is said.
            print(f"{STATE_NAME} cannot be read, the scheduled reports are off: {error}", file=sys.stderr, flush=True)
            return
        self.config, self.done, self.notices, self.raised = config, done, notices, raised

    def save(self) -> None:
        if self.data is None:
            return
        self.data.mkdir(parents=True, exist_ok=True)
        temporary = self.data / (STATE_NAME + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump({"config": self.config, "done": self.done, "notices": self.notices, "raised": self.raised},
                      stream, indent=2, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.data / STATE_NAME)

    def change(self, data: object, now: float) -> None:
        config = parse_config(data)
        before = self.config
        self.config = config
        try:
            self.save()
        except OSError:
            self.config = before
            raise
        kept = {item["id"] for item in config["schedules"] if item["enabled"] and config["enabled"]}
        self.done = {key: value for key, value in self.done.items() if key in {item["id"] for item in config["schedules"]}}
        self.retry.clear()
        self.looked = 0.0
        # The alarm of a schedule that no longer runs would stay for ever.
        for node, code, _ in list(self.raised.values()):
            if node.removeprefix("report-") not in kept:
                self._alarm(node, code, False, "", now)

    def station(self, identifier: str) -> dict[str, Any]:
        for item in self.config["stations"]:
            if item["id"] == identifier:
                return item
        raise ValueError("there is no station with that id")

    def report(self, period: str, text: str, station: str, now: float) -> dict[str, Any]:
        report = self.history.report(period, text, now)
        return compare.station_report(report, self.station(station)) if station else report

    def comparison(self, period: str, text: str, now: float) -> dict[str, Any]:
        return compare.compare(self.history, self.config["stations"], period, text, now)

    def files(self) -> list[dict[str, Any]]:
        if self.data is None:
            return []
        found = []
        try:
            for path in (self.data / FOLDER_NAME).iterdir():
                if FILE_NAME.fullmatch(path.name) and path.is_file():
                    found.append({"name": path.name, "size": path.stat().st_size, "written_s": path.stat().st_mtime})
        except OSError:
            return []
        return sorted(found, key=lambda item: (item["written_s"], item["name"]), reverse=True)

    def file(self, name: str) -> bytes | None:
        """The bytes of one written report. The path comes from the folder, never from the name asked for."""
        if self.data is None:
            return None
        try:
            for path in (self.data / FOLDER_NAME).iterdir():
                if path.name == name and FILE_NAME.fullmatch(path.name) and path.is_file():
                    return path.read_bytes()
        except OSError:
            return None
        return None

    def view(self) -> dict[str, Any]:
        return {"config": self.config, "storage": self.data is not None, "files": self.files(),
                "notices": self.notices[::-1]}

    def _notice(self, now: float, kind: str, schedule: str, date: str, detail: str = "") -> None:
        self.notices.append({"at_s": now, "kind": kind, "schedule": schedule, "date": date, "detail": detail[:200]})
        del self.notices[:-MAX_NOTICES]

    def _alarm(self, node: str, code: str, active: bool, message: str, now: float) -> None:
        key = f"{node} {code}"
        if active:
            if not self.config["notify_server"]:
                return
            self.raised[key] = [node, code, message[:200]]
        elif self.raised.pop(key, None) is None:
            return
        self.service.notice(node, code, active, message[:200], now)

    def tick(self, now: float) -> None:
        """Writes the reports that are due. A schedule runs once for each period, also after a restart."""
        if self.data is None or not self.config["enabled"] or 0 <= now - self.looked < LOOK_EVERY_S:
            return
        self.looked = now
        for schedule in self.config["schedules"]:
            identifier = schedule["id"]
            if not schedule["enabled"] or now < self.retry.get(identifier, 0):
                continue
            date = last_ended(schedule["period"], schedule["hour_utc"], now)
            if self.done.get(identifier) == date:
                continue
            node = f"report-{identifier}"
            try:
                over = self._write(schedule, date, now)
            except (OSError, ValueError) as error:
                self.retry[identifier] = now + RETRY_S
                print(f"the report of the schedule {identifier} was not written: {error}", file=sys.stderr, flush=True)
                if f"{node} {FAILED_CODE}" not in self.raised:
                    self._notice(now, "failed", identifier, date, type(error).__name__)
                    if schedule["notify"]:
                        self._alarm(node, FAILED_CODE, True, f"report {identifier} {date} not written", now)
            else:
                self.done[identifier] = date
                self.retry.pop(identifier, None)
                self._alarm(node, FAILED_CODE, False, "", now)
                if self.config["send_server"]:
                    self._queue(schedule, date, over)
                if schedule["notify"]:
                    self._notice(now, "ready", identifier, date)
                if over:
                    text = ", ".join(over)
                    self._notice(now, "attention", identifier, date, text)
                    if schedule["notify"]:
                        self._alarm(node, ATTENTION_CODE, True, f"critical alarms over the limit: {text}", now)
                else:
                    self._alarm(node, ATTENTION_CODE, False, "", now)
            try:
                self.save()
            except OSError as error:
                print(f"{STATE_NAME} cannot be written: {error}", file=sys.stderr, flush=True)

    def _queue(self, schedule: dict[str, Any], date: str, over: list[str]) -> None:
        assert self.data is not None
        word, limit = SENT_TEXTS[schedule["language"]]
        subject = f"NEXUSWAVE - {word} {schedule['id']} {date}"
        text = f"{subject}\n" + (f"{limit}: {', '.join(over)}\n" if over else "")
        files, size = [], 0
        for name in schedule["formats"]:
            path = self.data / FOLDER_NAME / f"{schedule['id']}_{date}.{name}"
            try:
                content = path.read_bytes()
            except OSError:
                continue
            if size + len(content) <= MAX_SENT_BYTES:  # one that does not fit stays on the page only
                size += len(content)
                files.append({"name": path.name, "data": base64.b64encode(content).decode("ascii")})
        self.outbox.append({"schedule": schedule["id"], "date": date,
                            "body": {"subject": subject[:150], "text": text[:4000], "files": files}})
        del self.outbox[:-MAX_OUTBOX]

    def take_outbox(self) -> list[dict[str, Any]]:
        waiting, self.outbox = self.outbox, []
        return waiting

    def sent(self, schedule: str, date: str, answer: dict[str, Any] | None, now: float) -> None:
        """What the server said about a report that was offered to it: only a failure is noted."""
        if answer is None:
            failed = ["server"]
        else:
            failed = [f"{channel}: {answer[channel]}" for channel in ("email", "telegram")
                      if answer.get(channel, "off") not in ("off", "sent")]
        if not failed:
            return
        self._notice(now, "send_failed", schedule, date, ", ".join(failed))
        try:
            self.save()
        except OSError as error:
            print(f"{STATE_NAME} cannot be written: {error}", file=sys.stderr, flush=True)

    def _write(self, schedule: dict[str, Any], date: str, now: float) -> list[str]:
        """Writes the files of one period and answers the stations over the limit of critical alarm time."""
        assert self.data is not None
        period = schedule["period"]
        period_of(period, date)
        if schedule["content"] == "comparison":
            data = self.comparison(period, date, now)
        else:
            data = self.report(period, date, schedule["station"], now)
        folder = self.data / FOLDER_NAME
        folder.mkdir(parents=True, exist_ok=True)
        for name in schedule["formats"]:
            path = folder / f"{schedule['id']}_{data['date']}.{name}"
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_bytes(export.render(data, name, schedule["language"]))
            os.replace(temporary, path)
        # Only the newest `keep` periods of this schedule stay.
        mine = [path for path in folder.iterdir()
                if FILE_NAME.fullmatch(path.name) and path.name.split("_")[0] == schedule["id"]]
        periods = sorted({path.stem for path in mine}, reverse=True)[schedule["keep"]:]
        for path in mine:
            if path.stem in periods:
                path.unlink()
        limit = schedule["critical_minutes"] * 60
        if not limit:
            return []
        stations = data if schedule["content"] == "comparison" else self.comparison(period, date, now)
        return [item["name"] for item in stations["stations"]
                if item["critical_s"] > limit and schedule["station"] in ("", item["id"])]
