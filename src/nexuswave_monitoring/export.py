"""NEXUSWAVE-MONITORING - reports and comparisons as PDF and CSV, in the eight languages of the web page.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from nexuswave_monitoring import pdf
from nexuswave_monitoring.history import report_csv

TEXTS_FILE = Path(__file__).resolve().parent / "web" / "i18n.json"
LANGUAGES = ("en", "es", "de", "fr", "it", "ja", "zh", "pt")
FORMATS = ("pdf", "csv", "json")
PERIOD_NAMES = {"day": "daily", "week": "weekly", "month": "monthly"}
COMPARISON_COLUMNS = ("station", "period", "previous", "name", "count", "min", "mean", "max", "raised", "alarm_s",
                      "critical_s", "lost_s", "simulated")


@lru_cache
def _texts() -> dict[str, dict[str, str]]:
    return json.loads(TEXTS_FILE.read_text(encoding="utf-8"))


def translator(language: str):
    texts = _texts()[language if language in LANGUAGES else "en"]
    return lambda key: texts.get(key) or _texts()["en"].get(key) or key.split(".", 1)[-1]


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def _duration(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"


def _notes(t, data: dict[str, Any]) -> list[str]:
    notes = [t("utc")]
    if data["simulated"]:
        notes.append(t("simulated.long"))
    if not data["complete"]:
        notes.append(t("incomplete"))
    return notes


def report_document(report: dict[str, Any], language: str) -> pdf.Document:
    t = translator(language)
    title = f"NEXUSWAVE · {t(PERIOD_NAMES[report['period']])} · {report['date']}"
    if report.get("station"):
        title += f" · {report['station']}"
    mark = lambda item: t("simulated") if item["simulated"] else ""  # noqa: E731
    readings = [[item["node_id"], t(f"m.{item['metric']}"), _number(item["min"]), _number(item["mean"]),
                 _number(item["max"]), str(item["count"]), mark(item)] for item in report["readings"]]
    alarms = [[t(f"severity.{item['severity']}"), item["node_id"], t(f"c.{item['code']}"), str(item["raised"]),
               _duration(item["active_s"]), mark(item)] for item in report["alarms"]]
    return pdf.Document(title, _notes(t, report), [
        pdf.Section(t("readings"), [t("node"), t("reading"), t("min"), t("mean"), t("max"), t("samples"), ""], readings),
        pdf.Section(t("tab.alarms"), [t("severity"), t("node"), t("alarm"), t("raised"), t("active.time"), ""], alarms),
    ])


def comparison_document(comparison: dict[str, Any], language: str) -> pdf.Document:
    t = translator(language)
    title = f"NEXUSWAVE · {t('view.comparison')} · {t(PERIOD_NAMES[comparison['period']])} · {comparison['date']}"
    stations = comparison["stations"]
    summary = []
    for item in stations:
        before = item["previous"]
        if not item["has_data"]:
            summary.append([item["name"], t("no_data"), "", "", "", ""])
            continue
        summary.append([item["name"], str(item["raised"]), str(before["raised"]) if before["has_data"] else t("no_data"),
                        _duration(item["alarm_s"]), _duration(item["critical_s"]), _duration(item["lost_s"])])
    values = []
    for item in stations:
        for metric, now in item["metrics"].items():
            before = item["previous"]["metrics"].get(metric)
            values.append([item["name"], t(f"m.{metric}"), _number(now["min"]), _number(now["mean"]), _number(now["max"]),
                           "" if before is None else _number(before["mean"]),
                           "" if before is None else f"{now['mean'] - before['mean']:+.2f}"])
    notes = _notes(t, comparison) + [f"{t('previous')}: {comparison['previous_date']}"]
    return pdf.Document(title, notes, [
        pdf.Section(t("stations"), [t("station.name"), t("raised"), f"{t('raised')} ({t('previous')})", t("time.alarm"),
                                    t("time.critical"), t("time.lost")], summary),
        pdf.Section(t("readings"), [t("station.name"), t("reading"), t("min"), t("mean"), t("max"),
                                    f"{t('mean')} ({t('previous')})", t("change")], values),
    ])


def _cell(value: object) -> object:
    """A spreadsheet must not take a name that someone wrote for a formula."""
    return "'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def comparison_csv(comparison: dict[str, Any]) -> str:
    """A row per station with its alarms and one per station and reading; `previous` is 1 for the period before."""
    out = io.StringIO()
    writer = csv.DictWriter(out, COMPARISON_COLUMNS, restval="", extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    for item in comparison["stations"]:
        for previous, date, data in ((0, comparison["date"], item), (1, comparison["previous_date"], item["previous"])):
            base = {"station": _cell(item["name"]), "period": date, "previous": previous, "simulated": data["simulated"]}
            if not data["has_data"]:
                continue
            writer.writerow({**base, **{key: data[key] for key in ("raised", "alarm_s", "critical_s", "lost_s")}})
            for metric, values in data["metrics"].items():
                writer.writerow({**base, **values, "name": metric})
    return out.getvalue()


def render(data: dict[str, Any], format: str, language: str) -> bytes:
    """A report or a comparison (it has `stations`) in one of the FORMATS."""
    comparison = "stations" in data
    if format == "json":
        return (json.dumps(data, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if format == "csv":
        return (comparison_csv(data) if comparison else report_csv(data)).encode("utf-8")
    document = comparison_document(data, language) if comparison else report_document(data, language)
    return pdf.render(document, language)


LOG_COLUMNS = ("node_id", "code", "severity", "began_utc", "ended_utc", "active_s", "value", "simulated", "silenced")
POINT_COLUMNS = ("time_utc", "node_id", "metric", "min", "mean", "max", "samples", "simulated")


def _utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _table(columns: tuple[str, ...], rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, columns, restval="", lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({key: _cell(value) if isinstance(value, str) else value for key, value in row.items()} for row in rows)
    return out.getvalue()


def log_csv(log: list[dict[str, Any]]) -> str:
    """The alarm history; an alarm still active has no end and no duration."""
    return _table(LOG_COLUMNS, [{
        **{key: item[key] for key in ("node_id", "code", "severity", "simulated", "silenced")},
        "began_utc": _utc(item["began_s"]), "ended_utc": "" if item["ended_s"] is None else _utc(item["ended_s"]),
        "active_s": "" if item["ended_s"] is None else round(item["ended_s"] - item["began_s"]),
        "value": "" if item["value"] is None else item["value"],
    } for item in log])


def points_csv(history: dict[str, Any]) -> str:
    """The points of one chart."""
    return _table(POINT_COLUMNS, [{
        "time_utc": _utc(point["t"]), "node_id": history["node_id"], "metric": history["metric"], "min": point["min"],
        "mean": round(point["mean"], 4), "max": point["max"], "samples": point["count"], "simulated": point["simulated"],
    } for point in history["points"]])
