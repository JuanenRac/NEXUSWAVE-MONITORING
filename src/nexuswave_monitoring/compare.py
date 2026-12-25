"""NEXUSWAVE-MONITORING - comparison of the broadcast stations: each one is a named group of nodes.

For a day, a week or a month (UTC) and the one before it: the readings of the nodes of each station together, how many
alarms were raised and how long there was one. Without stations of its own, every node is compared by itself.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

from typing import Any

from nexuswave_monitoring.history import History, period_of, previous_date
from nexuswave_monitoring.service import LOST_CODE


def seconds_covered(spans: list[tuple[float, float]]) -> float:
    """The length of the union of the spans: two alarms at once count once."""
    total, reached = 0.0, float("-inf")
    for begin, end in sorted(spans):
        if end > reached:
            total += end - max(begin, reached)
            reached = end
    return round(total, 1)


def _one(report: dict[str, Any], rows: list[tuple[Any, ...]], nodes: set[str]) -> dict[str, Any]:
    start, end = report["from_s"], report["to_s"]
    readings: dict[str, list[float]] = {}  # [count, minimum, maximum, sum]
    simulated = False
    for item in report["readings"]:
        if item["node_id"] not in nodes:
            continue
        simulated = simulated or item["simulated"]
        total = item["mean"] * item["count"]
        entry = readings.get(item["metric"])
        readings[item["metric"]] = [item["count"], item["min"], item["max"], total] if entry is None else [
            entry[0] + item["count"], min(entry[1], item["min"]), max(entry[2], item["max"]), entry[3] + total]
    raised = 0
    spans: dict[str, list[tuple[float, float]]] = {"any": [], "critical": [], "lost": []}
    for node, code, severity, began, ended, sim in rows:
        if node not in nodes:
            continue
        span = (max(began, start), min(end if ended is None else ended, end))
        if span[1] < span[0]:
            continue
        raised += began >= start
        simulated = simulated or bool(sim)
        spans["any"].append(span)
        if severity == "critical":
            spans["critical"].append(span)
        if code == LOST_CODE:
            spans["lost"].append(span)
    return {
        "has_data": bool(readings or spans["any"]), "simulated": simulated, "raised": raised,
        "alarm_s": seconds_covered(spans["any"]), "critical_s": seconds_covered(spans["critical"]),
        "lost_s": seconds_covered(spans["lost"]),
        "metrics": {metric: {"count": int(count), "min": low, "max": high, "mean": round(total / count, 4)}
                    for metric, (count, low, high, total) in sorted(readings.items())},
    }


def compare(history: History, stations: list[dict[str, Any]], period: str, text: str, now: float) -> dict[str, Any]:
    """Each station in the period, with the same figures of the period before it under `previous`."""
    first, _ = period_of(period, text)
    current = history.report(period, text, now)
    before = history.report(period, previous_date(period, first), now)
    if not stations:
        nodes = {item["node_id"] for report in (current, before) for item in [*report["readings"], *report["alarms"]]}
        stations = [{"id": node, "name": node, "nodes": [node]} for node in sorted(nodes)]
    rows = [history.alarm_spans(report["from_s"], report["to_s"]) for report in (current, before)]
    result = []
    for station in stations:
        nodes = set(station["nodes"])
        item = _one(current, rows[0], nodes)
        result.append({"id": station["id"], "name": station["name"], "nodes": sorted(nodes), **item,
                       "previous": _one(before, rows[1], nodes)})
    return {
        "period": period, "date": current["date"], "previous_date": before["date"], "time_zone": "UTC",
        "from_s": current["from_s"], "to_s": current["to_s"], "complete": current["complete"],
        "simulated": any(item["simulated"] for item in result), "stations": result,
    }


def station_report(report: dict[str, Any], station: dict[str, Any]) -> dict[str, Any]:
    """A report with only the nodes of one station."""
    nodes = set(station["nodes"])
    kept = {key: [item for item in report[key] if item["node_id"] in nodes] for key in ("readings", "alarms", "days")}
    simulated = any(item["simulated"] for item in [*kept["readings"], *kept["alarms"]])
    return {**report, **kept, "simulated": simulated, "station": station["name"]}
