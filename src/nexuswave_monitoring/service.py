"""NEXUSWAVE-MONITORING - broadcast monitoring: readings of the nodes in, alarm messages out, and a report.

Nothing here opens a connection or reads a clock: the caller gives the messages and the time.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nexuswave_monitoring.alarms import AlarmEngine, Event, Rule

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "service.json"
SOURCE = "monitoring"
SIMULATED_MARK = " [simulated]"  # ends the message of an alarm raised by simulated readings
LOST_CODE = "telemetry_lost"
NOTICE_CODES = ("report_attention", "report_failed")  # alarms about the scheduled reports
SEVERITIES = ("info", "warning", "critical")
NODE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
LIMIT_KEYS = {"code", "metric", "below", "above", "severity", "hysteresis", "raise_after_s", "clear_after_s"}
MAX_PENDING = 1000
MAX_NODES = 256
MAX_METRICS = 64  # last values kept for each node
ABSOLUTE = {"clock_drift_ppm"}  # the limit holds in both directions


def _number(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        return False


@dataclass(frozen=True)
class Limit:
    code: str
    metric: str
    severity: str
    rule: Rule


@dataclass(frozen=True)
class ServiceConfig:
    limits: list[Limit]
    lost_after_s: float
    resend_after_s: float


def parse_service_config(data: dict[str, Any]) -> ServiceConfig:
    """Reads the settings strictly: an unknown setting, a repeated code or a wrong value is a ValueError."""
    if not isinstance(data, dict) or set(data) != {"limits", "telemetry_lost_after_s", "resend_after_s"}:
        raise ValueError("the service configuration has exactly limits, telemetry_lost_after_s and resend_after_s")
    for key in ("telemetry_lost_after_s", "resend_after_s"):
        if not _number(data[key]) or data[key] <= 0:
            raise ValueError(f"{key} must be a number of seconds above 0")
    limits: list[Limit] = []
    codes = {LOST_CODE, *NOTICE_CODES}
    if not isinstance(data["limits"], list) or not all(isinstance(item, dict) for item in data["limits"]):
        raise ValueError("limits must be a list of objects")
    for item in data["limits"]:
        unknown = sorted(set(item) - LIMIT_KEYS)
        if unknown:
            raise ValueError("unknown setting in a limit: " + ", ".join(unknown))
        code, metric, severity = item.get("code"), item.get("metric"), item.get("severity")
        if not isinstance(code, str) or not isinstance(metric, str) or severity not in SEVERITIES:
            raise ValueError(f"a limit needs code, metric and a severity of {', '.join(SEVERITIES)}: {item!r}")
        if code in codes:
            raise ValueError(f"the code {code!r} is used twice or is reserved")
        codes.add(code)
        if ("below" in item) == ("above" in item):
            raise ValueError(f"the limit {code!r} needs exactly one of below and above")
        for key in ("below", "above", "hysteresis", "raise_after_s", "clear_after_s"):
            if key in item and (not _number(item[key]) or (key not in ("below", "above") and item[key] < 0)):
                raise ValueError(f"{key} of {code!r} is not a valid number")
        rule = Rule(code, item.get("below"), item.get("above"), item.get("hysteresis", 0.0),
                    item.get("raise_after_s", 0.0), item.get("clear_after_s", 0.0))
        limits.append(Limit(code, metric, severity, rule))
    return ServiceConfig(limits, float(data["telemetry_lost_after_s"]), float(data["resend_after_s"]))


def load_service_config(path: Path = CONFIG_FILE) -> ServiceConfig:
    return parse_service_config(json.loads(path.read_text(encoding="utf-8")))


class Report:
    """What a period held: the range of every reading and the time each alarm was active."""

    def __init__(self) -> None:
        self.start: float | None = None
        self.end: float | None = None
        self.readings: dict[str, dict[str, list[float]]] = {}  # [count, minimum, maximum, sum]
        self.alarms: dict[tuple[str, str], list[float]] = {}  # [times raised, seconds active]
        self.open: dict[tuple[str, str], float] = {}

    def moment(self, now: float) -> None:
        self.start = now if self.start is None else min(self.start, now)
        self.end = now if self.end is None else max(self.end, now)

    def reading(self, node_id: str, metric: str, value: float, now: float) -> None:
        self.moment(now)
        entry = self.readings.setdefault(node_id, {}).get(metric)
        if entry is None:
            self.readings[node_id][metric] = [1, value, value, value]
        else:
            entry[:] = [entry[0] + 1, min(entry[1], value), max(entry[2], value), entry[3] + value]

    def alarm(self, node_id: str, code: str, active: bool, now: float) -> None:
        self.moment(now)
        key = (node_id, code)
        if active and key not in self.open:
            self.open[key] = now
            self.alarms.setdefault(key, [0, 0.0])[0] += 1
        elif not active and key in self.open:
            self.alarms[key][1] += now - self.open.pop(key)

    def as_dict(self) -> dict[str, Any]:
        """Alarms still active count up to the last moment of the period."""
        nodes = {
            node: {metric: {"count": int(count), "min": low, "max": high, "mean": round(total / count, 4)}
                   for metric, (count, low, high, total) in sorted(metrics.items())}
            for node, metrics in sorted(self.readings.items())
        }
        alarms = [
            {"node_id": node, "code": code, "raised": int(raised), "active": (node, code) in self.open,
             "active_s": round(seconds + ((self.end - self.open[node, code]) if (node, code) in self.open else 0), 3)}
            for (node, code), (raised, seconds) in sorted(self.alarms.items())
        ]
        return {"from_s": self.start, "to_s": self.end, "nodes": nodes, "alarms": alarms}


class MonitorService:
    """Turns the readings of the nodes into node.alarm.event messages, which wait in `pending` to be delivered."""

    def __init__(self, config: ServiceConfig, simulated: bool = False) -> None:
        self.config = config
        self.all_simulated = simulated  # every reading this run takes is simulated
        self.simulated: set[str] = set()  # nodes whose readings say they are simulated
        self.messages: dict[tuple[str, str], str] = {}  # the text of each active alarm, to send it again
        self.limits = {limit.code: limit for limit in config.limits}
        self.engine = AlarmEngine([limit.rule for limit in config.limits])
        self.pending: deque[dict[str, Any]] = deque(maxlen=MAX_PENDING)
        self.report = Report()
        self.events: list[Event] = []  # changes not yet taken by the caller
        self.rejected = 0  # messages and values that were not readings
        self.seen: dict[str, float] = {}
        self.lost: set[str] = set()
        self.counters: dict[str, tuple[int, int]] = {}  # node: RTP received and lost
        self.resent: float | None = None
        self.latest: dict[str, dict[str, float]] = {}  # node: the last value of each reading
        self.notices: set[tuple[str, str]] = set()  # alarms of the service itself, such as those of the reports
        # Set by the caller: told every reading taken, and asked whether an alarm is silenced.
        self.observer: Callable[[str, str, float, bool, float], None] | None = None
        self.silenced: Callable[[str, str, float], bool] | None = None

    def severity(self, code: str) -> str:
        if code in NOTICE_CODES:
            return "warning"
        limit = self.limits.get(code)
        return "critical" if code == LOST_CODE or limit is None else limit.severity

    def is_simulated(self, node_id: str) -> bool:
        return self.all_simulated or node_id in self.simulated

    def set_config(self, config: ServiceConfig, now: float) -> None:
        """New limits while running. An alarm whose limit is gone is cleared; the others keep their state."""
        codes = {limit.code for limit in config.limits}
        for node, code in sorted(self.engine.active):
            if code not in codes:
                del self.engine.active[node, code]
                self._change(node, code, False, now)
        self.config = config
        self.limits = {limit.code: limit for limit in config.limits}
        self.engine.rules = {limit.code: limit.rule for limit in config.limits}
        self.engine.pending.clear()

    def _text(self, node_id: str, reading: str) -> str:
        """The message of a raised alarm: the reading, marked when it is a simulated one."""
        if not self.is_simulated(node_id):
            return reading[:256]
        return reading[:256 - len(SIMULATED_MARK)] + SIMULATED_MARK

    def _send(self, node_id: str, code: str, active: bool, now: float) -> None:
        # A silence holds back what would be raised or sent again. Clearing is always sent.
        if active and self.silenced is not None and self.silenced(node_id, code, now):
            return
        payload: dict[str, Any] = {"code": code, "severity": self.severity(code), "active": active, "node_id": node_id}
        if active and (message := self.messages.get((node_id, code))):
            payload["message"] = message
        self.pending.append({
            "schema_version": "0.0.1", "msg_type": "node.alarm.event", "msg_id": str(uuid.uuid4()),
            "timestamp_ms": max(0, int(now * 1000)), "source": SOURCE, "payload": payload,
        })

    def _change(self, node_id: str, code: str, active: bool, now: float, value: float | None = None) -> None:
        self.events.append(Event(node_id, code, "raised" if active else "cleared", value, now))
        self.report.alarm(node_id, code, active, now)
        if active:
            self.messages[node_id, code] = self._text(node_id, "" if value is None else f"{self.limits[code].metric} {value:g}").strip()
        else:
            self.messages.pop((node_id, code), None)
        self._send(node_id, code, active, now)

    def remember_notice(self, node_id: str, code: str, message: str) -> None:
        """An alarm of the service that was active before a restart: sent again with the others."""
        self.notices.add((node_id, code))
        self.messages[node_id, code] = message

    def notice(self, node_id: str, code: str, active: bool, message: str, now: float) -> None:
        """Raises or clears an alarm that the service makes itself, not from a reading of a node."""
        if active:
            self.remember_notice(node_id, code, message)
        elif (node_id, code) in self.notices:
            self.notices.discard((node_id, code))
            self.messages.pop((node_id, code), None)
        else:
            return
        self.events.append(Event(node_id, code, "raised" if active else "cleared", None, now))
        self.report.alarm(node_id, code, active, now)
        self._send(node_id, code, active, now)

    def reading(self, node_id: str, metric: str, value: object, now: float) -> None:
        if NODE_ID.fullmatch(node_id) is None or not _number(value) or (node_id not in self.seen and len(self.seen) >= MAX_NODES):
            self.rejected += 1
            return
        number = float(value)  # type: ignore[arg-type]
        self.seen[node_id] = now
        if node_id in self.lost:
            self.lost.discard(node_id)
            self.events.append(Event(node_id, LOST_CODE, "cleared", None, now))
            self.report.alarm(node_id, LOST_CODE, False, now)
            self.messages.pop((node_id, LOST_CODE), None)
            self._send(node_id, LOST_CODE, False, now)
        self.report.reading(node_id, metric, number, now)
        latest = self.latest.setdefault(node_id, {})
        if metric in latest or len(latest) < MAX_METRICS:
            latest[metric] = number
        if self.observer is not None:
            self.observer(node_id, metric, number, self.is_simulated(node_id), now)
        for limit in self.config.limits:
            if limit.metric != metric:
                continue
            event = self.engine.update(node_id, limit.code, abs(number) if metric in ABSOLUTE else number, now)
            if event:
                self._change(node_id, limit.code, event.kind == "raised", now, number)

    def telemetry(self, message: object, now: float) -> None:
        """A message of the contract whose payload is telemetry (node_id and metrics), for example audio.mpx.status."""
        payload = message.get("payload") if isinstance(message, dict) else None
        if not isinstance(payload, dict) or not isinstance(payload.get("node_id"), str) or not isinstance(payload.get("metrics"), dict):
            self.rejected += 1
            return
        if payload.get("simulated") is True and NODE_ID.fullmatch(payload["node_id"]) and len(self.simulated) < MAX_NODES:
            self.simulated.add(payload["node_id"])
        for metric, value in payload["metrics"].items():
            self.reading(payload["node_id"], metric, value, now)

    def chain(self, status: object, now: float) -> None:
        """The answer of GET /api/v1/chain: level, clock drift and the share of RTP packets lost since the last one."""
        nodes = status.get("nodes") if isinstance(status, dict) else None
        for node in nodes if isinstance(nodes, list) else []:
            if not isinstance(node, dict) or not isinstance(node.get("node_id"), str):
                self.rejected += 1
                continue
            name = node["node_id"]
            if status.get("simulated") is True and NODE_ID.fullmatch(name) and len(self.simulated) < MAX_NODES:
                self.simulated.add(name)
            for metric in ("level_dbfs", "clock_drift_ppm"):
                if metric in node:
                    self.reading(name, metric, node[metric], now)
            rtp = node.get("rtp")
            if isinstance(rtp, dict) and _number(rtp.get("received")) and _number(rtp.get("lost")):
                received, lost = int(rtp["received"]), int(rtp["lost"])
                before = self.counters.get(name)
                self.counters[name] = (received, lost)
                if before is not None and received >= before[0] and lost >= before[1]:
                    total = received - before[0] + lost - before[1]
                    if total:
                        self.reading(name, "rtp_loss_percent", 100 * (lost - before[1]) / total, now)

    def seed(self, active: Iterable[object], now: float) -> None:
        """Takes the active alarms the server already has, so that a restarted monitor can clear them.

        The report counts each one from the time the server says it began, and its message is kept."""
        for alarm in active:
            if not isinstance(alarm, dict) or not isinstance(alarm.get("node_id"), str):
                continue
            node, code = alarm["node_id"], alarm.get("code")
            if code == LOST_CODE:
                self.lost.add(node)
            elif code in self.limits:
                self.engine.active[(node, code)] = bool(alarm.get("acknowledged"))
            else:
                continue
            self.seen.setdefault(node, now)
            since = alarm.get("since_ms")
            began = since / 1000 if _number(since) and 0 <= since <= now * 1000 else now
            self.report.alarm(node, str(code), True, began)
            text = alarm.get("message")
            if isinstance(text, str) and text:
                self.messages.setdefault((node, str(code)), text[:256])

    def tick(self, now: float) -> None:
        """Raises telemetry_lost for the nodes that stopped reporting and sends the active alarms again from time to time."""
        for node, last in self.seen.items():
            if node not in self.lost and now - last > self.config.lost_after_s:
                self.lost.add(node)
                self.events.append(Event(node, LOST_CODE, "raised", None, now))
                self.report.alarm(node, LOST_CODE, True, now)
                if self.is_simulated(node):
                    self.messages[node, LOST_CODE] = SIMULATED_MARK.strip()
                self._send(node, LOST_CODE, True, now)
        if self.resent is None:
            self.resent = now
        elif now - self.resent >= self.config.resend_after_s:
            # The server keeps one alarm per node and code: sending it again only restores what it may have lost.
            self.resent = now
            for node, code in sorted(self.active()):
                self._send(node, code, True, now)

    def active(self) -> set[tuple[str, str]]:
        return set(self.engine.active) | {(node, LOST_CODE) for node in self.lost} | self.notices
