"""NEXUSWAVE-MONITORING - what NEXUSWAVE-SERVER knows and the web page shows: the broadcast log, the changes because of
silence, the power timetable and the live texts of the RDS. Read only, with the token of the person who is signed in, so
that the roles of the server hold. Every value is checked; a part the server does not offer is said to be missing.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import math
from typing import Any

from nexuswave_monitoring.accounts import ServerApi, Unreachable
from nexuswave_monitoring.service import NODE_ID

READINGS = ("broadcast_log", "silence", "power", "rds")
ASKED_ENTRIES = 500
SHOWN_ENTRIES = 50
SHOWN_SILENCES = 20
MAX_NODES = 256


class Missing(Exception):
    def __init__(self, error: str) -> None:
        super().__init__(error)
        self.error = error


def _text(value: object, length: int = 128) -> str:
    return value[:length] if isinstance(value, str) else ""


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if -1e15 < value < 1e15 and math.isfinite(value) else None


def _ask(api: ServerApi, path: str, token: str) -> dict[str, Any]:
    status, answer = api.request(path, token)
    if status == 200:
        return answer
    raise Missing({401: "not_allowed", 403: "role_not_allowed", 404: "not_offered", 429: "too_many_attempts"}.get(status, "other"))


def _entry(entry: object) -> dict[str, Any] | None:
    if not isinstance(entry, dict) or _number(entry.get("start_ms")) is None:
        return None
    return {
        "start_ms": _number(entry.get("start_ms")), "end_ms": _number(entry.get("end_ms")),
        "source": _text(entry.get("source_name")) or _text(entry.get("source")),
        "profile": _text(entry.get("profile_name")) or _text(entry.get("profile")),
        "reason": _text(entry.get("reason"), 16), "by": _text(entry.get("by"), 64),
        "interrupted": entry.get("interrupted") is True, "simulated": entry.get("simulated") is True,
    }


def _emission(api: ServerApi, token: str) -> dict[str, Any]:
    answer = _ask(api, f"/api/v1/emission?limit={ASKED_ENTRIES}", token)
    rows = answer.get("entries")
    entries = [found for found in map(_entry, rows if isinstance(rows, list) else []) if found]
    return {"recording": answer.get("available") is True, "simulated": answer.get("simulated") is True, "entries": entries}


def _power(api: ServerApi, token: str, node: str) -> dict[str, Any]:
    answer = _ask(api, f"/api/v1/nodes/{node}/power-schedule", token)
    programme = answer.get("programme") if isinstance(answer.get("programme"), dict) else {}
    coming = answer.get("next") if isinstance(answer.get("next"), dict) else None
    return {
        "enabled": programme.get("enabled") is True, "max_w": _number(programme.get("max_w")),
        "level_w": _number(answer.get("level_w")), "reason": _text(answer.get("reason"), 16),
        "next": None if coming is None else {"at_ms": _number(coming.get("at_ms")), "power_w": _number(coming.get("power_w"))},
        "clock_ok": answer.get("clock_ok") is not False, "simulated": answer.get("simulated") is True,
    }


def _rds(api: ServerApi, token: str, node: str) -> dict[str, Any]:
    answer = _ask(api, f"/api/v1/nodes/{node}/rds-live", token)
    programme = answer.get("programme") if isinstance(answer.get("programme"), dict) else {}
    names = answer.get("ps")
    return {
        "enabled": programme.get("enabled") is True,
        "ps": [_text(name, 16) for name in names[:16]] if isinstance(names, list) else [],
        "radiotext": _text(answer.get("radiotext")), "slot": _text(answer.get("slot"), 64),
        "sent_ms": _number(answer.get("sent_ms")), "clock_ok": answer.get("clock_ok") is not False,
    }


def _part(work, *arguments) -> dict[str, Any]:
    try:
        return work(*arguments)
    except Missing as missing:
        return {"error": missing.error}


def collect(api: ServerApi, token: str, wanted: tuple[str, ...], node: str = "") -> dict[str, Any]:
    """The parts in `wanted`, for `node` or else the first node of the server. A server that does not answer is said."""
    result: dict[str, Any] = {"available": True, "reason": None, "readings": list(wanted), "nodes": [], "node": ""}
    try:
        if "power" in wanted or "rds" in wanted:
            listed = _part(_ask, api, "/api/v1/nodes", token).get("nodes")
            result["nodes"] = [
                {"node_id": item["node_id"], "online": item.get("online") is True}
                for item in (listed if isinstance(listed, list) else [])[:MAX_NODES]
                if isinstance(item, dict) and isinstance(item.get("node_id"), str) and NODE_ID.fullmatch(item["node_id"])
            ]
            names = [item["node_id"] for item in result["nodes"]]
            result["node"] = node if node in names else (names[0] if names else "")
            for name, work in (("power", _power), ("rds", _rds)):
                if name in wanted and result["node"]:
                    result[name] = _part(work, api, token, result["node"])
        if "broadcast_log" in wanted or "silence" in wanted:
            emission = _part(_emission, api, token)
            entries = emission.pop("entries", [])
            if "broadcast_log" in wanted:
                result["broadcast_log"] = {**emission, "entries": entries[:SHOWN_ENTRIES]}
            if "silence" in wanted:
                silent = [entry for entry in entries if entry["reason"] == "silence"]
                result["silence"] = {**emission, "entries": silent[:SHOWN_SILENCES]}
    except Unreachable:
        return {**unavailable("server_unreachable", wanted)}
    return result


def unavailable(reason: str, wanted: tuple[str, ...]) -> dict[str, Any]:
    return {"available": False, "reason": reason, "readings": list(wanted), "nodes": [], "node": ""}


def demo(wanted: tuple[str, ...], now: float) -> dict[str, Any]:
    """Made-up values, every one marked as simulated, to look at the page without a server."""
    at = int(now * 1000)
    entry = {"profile": "Day", "by": "", "interrupted": False, "simulated": True}
    entries = [
        {**entry, "start_ms": at - 600_000, "end_ms": None, "source": "Studio link", "reason": "default"},
        {**entry, "start_ms": at - 660_000, "end_ms": at - 600_000, "source": "Backup playlist", "reason": "silence"},
        {**entry, "start_ms": at - 4_200_000, "end_ms": at - 660_000, "source": "Studio link", "reason": "schedule"},
    ]
    result: dict[str, Any] = {"available": True, "reason": None, "readings": list(wanted),
                              "nodes": [{"node_id": "transmitter-1", "online": True}], "node": "transmitter-1"}
    if "broadcast_log" in wanted:
        result["broadcast_log"] = {"recording": True, "simulated": True, "entries": entries}
    if "silence" in wanted:
        result["silence"] = {"recording": True, "simulated": True, "entries": [entries[1]]}
    if "power" in wanted:
        result["power"] = {"enabled": True, "max_w": 100.0, "level_w": 80.0, "reason": "slot",
                           "next": {"at_ms": at + 3_600_000, "power_w": 40.0}, "clock_ok": True, "simulated": True}
    if "rds" in wanted:
        result["rds"] = {"enabled": True, "ps": ["NEXUS FM"], "radiotext": "Simulated radio text", "slot": "",
                         "sent_ms": at - 30_000, "clock_ok": True, "simulated": True}
    return result
