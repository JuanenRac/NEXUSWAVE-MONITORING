"""NEXUSWAVE-MONITORING - what can be changed while the service runs: limits, retention and silences.

The shipped limits stay in config/service.json. Only the differences are kept, in `settings.json` of the data folder, so
that an update of the service keeps them. The result is checked by the same strict reader as the shipped file.

A silence stops the alarm messages to the server for a node and a code (or all of them) until it expires. The alarm is
still raised, shown and kept in the history.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import copy
import json
import os
import uuid
from pathlib import Path
from typing import Any

from nexuswave_monitoring.history import HistoryConfig, whole_setting
from nexuswave_monitoring.service import LOST_CODE, NODE_ID, NOTICE_CODES, ServiceConfig, parse_service_config

EDITABLE = ("enabled", "value", "hysteresis", "raise_after_s", "clear_after_s")
ANY = "*"
MAX_SILENCES = 100
MAX_SILENCE_MIN = 7 * 24 * 60
MAX_REASON = 120


def merged(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """The service configuration with the overrides applied; a disabled limit is left out."""
    data = copy.deepcopy(base)
    limits = []
    for limit in data["limits"]:
        change = overrides.get(limit["code"], {})
        if change.get("enabled") is False:
            continue
        for key, value in change.items():
            if key == "value":
                limit["below" if "below" in limit else "above"] = value
            elif key != "enabled":
                limit[key] = value
        limits.append(limit)
    data["limits"] = limits
    return data


class Settings:
    """Not thread safe by itself: the caller holds its own lock."""

    def __init__(self, base: dict[str, Any], history: HistoryConfig, path: Path | None = None) -> None:
        parse_service_config(base)
        self.base = base
        self.path = path
        self.limits: dict[str, dict[str, Any]] = {}
        self.retention_hours = history.retention_hours
        self.summary_days = history.summary_days
        self.silences: list[dict[str, Any]] = []
        if path is not None and path.is_file():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict) or set(saved) != {"limits", "retention_hours", "summary_days", "silences"}:
                raise ValueError(f"{path.name} is not a settings file of this service")
            # A code that a newer configuration no longer has is forgotten.
            known = {limit["code"] for limit in base["limits"]}
            self.limits = self._checked({code: change for code, change in saved["limits"].items() if code in known})
            self.retention_hours = whole_setting("retention_hours", saved["retention_hours"])
            self.summary_days = whole_setting("summary_days", saved["summary_days"])
            self.silences = [item for item in saved["silences"] if self._valid_silence(item)][:MAX_SILENCES]

    @property
    def config(self) -> ServiceConfig:
        return parse_service_config(merged(self.base, self.limits))

    def _checked(self, limits: object) -> dict[str, dict[str, Any]]:
        if not isinstance(limits, dict):
            raise ValueError("limits must be an object of codes")
        known = {limit["code"] for limit in self.base["limits"]}
        for code, change in limits.items():
            if code not in known:
                raise ValueError(f"unknown alarm code: {code!r}")
            if not isinstance(change, dict) or set(change) - set(EDITABLE):
                raise ValueError(f"only {', '.join(EDITABLE)} of a limit can be changed")
            if "enabled" in change and not isinstance(change["enabled"], bool):
                raise ValueError("enabled is true or false")
            for key in set(change) - {"enabled"}:
                value = change[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not -1e9 <= value <= 1e9:
                    raise ValueError(f"{key} of {code!r} is not a valid number")
        # A disabled limit is checked too, so that enabling it later cannot fail.
        parse_service_config(merged(self.base, {code: {k: v for k, v in change.items() if k != "enabled"}
                                                for code, change in limits.items()}))
        # Only what differs from the shipped value is kept: a later version can then change the others.
        shipped = {limit["code"]: {"enabled": True, "hysteresis": 0, "raise_after_s": 0, "clear_after_s": 0, **limit,
                                   "value": limit.get("below", limit.get("above"))} for limit in self.base["limits"]}
        different = {code: {k: v for k, v in change.items() if v != shipped[code][k]} for code, change in limits.items()}
        return {code: change for code, change in different.items() if change}

    def change(self, data: object) -> None:
        """Takes `limits`, `retention_hours` and `summary_days`, all of them or none."""
        if not isinstance(data, dict) or not data or set(data) - {"limits", "retention_hours", "summary_days"}:
            raise ValueError("the settings that can be changed are limits, retention_hours and summary_days")
        limits = self.limits
        if "limits" in data:
            if not isinstance(data["limits"], dict):
                raise ValueError("limits must be an object of codes")
            if not all(isinstance(change, dict) for change in data["limits"].values()):
                raise ValueError("only objects change a limit")
            # A change of a limit adds to what was already changed of it.
            limits = self._checked({**self.limits, **{code: {**self.limits.get(code, {}), **change}
                                                      for code, change in data["limits"].items()}})
        retention = whole_setting("retention_hours", data.get("retention_hours", self.retention_hours))
        summary = whole_setting("summary_days", data.get("summary_days", self.summary_days))
        before = (self.limits, self.retention_hours, self.summary_days)
        self.limits, self.retention_hours, self.summary_days = limits, retention, summary
        try:
            self.save()
        except OSError:
            self.limits, self.retention_hours, self.summary_days = before
            raise

    def table(self) -> list[dict[str, Any]]:
        """Every limit as it is now, with the shipped value beside it."""
        rows = []
        for limit in self.base["limits"]:
            change = self.limits.get(limit["code"], {})
            side = "below" if "below" in limit else "above"
            rows.append({
                "code": limit["code"], "metric": limit["metric"], "severity": limit["severity"], "side": side,
                "enabled": change.get("enabled", True), "value": change.get("value", limit[side]),
                "shipped": limit[side],
                **{key: change.get(key, limit.get(key, 0)) for key in ("hysteresis", "raise_after_s", "clear_after_s")},
            })
        return rows

    def _valid_silence(self, item: object) -> bool:
        if not isinstance(item, dict) or set(item) != {"id", "node_id", "code", "until_s", "reason"}:
            return False
        codes = {ANY, LOST_CODE, *NOTICE_CODES} | {limit["code"] for limit in self.base["limits"]}
        node, until = item["node_id"], item["until_s"]
        return (isinstance(item["id"], str) and isinstance(node, str) and (node == ANY or bool(NODE_ID.fullmatch(node)))
                and isinstance(item["code"], str) and item["code"] in codes
                and isinstance(until, (int, float)) and not isinstance(until, bool) and 0 <= until < 4e11
                and isinstance(item["reason"], str) and len(item["reason"]) <= MAX_REASON and item["reason"].isprintable())

    def add_silence(self, data: object, now: float) -> dict[str, Any]:
        if not isinstance(data, dict) or set(data) - {"node_id", "code", "minutes", "reason"}:
            raise ValueError("a silence has node_id, code, minutes and reason")
        minutes = data.get("minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= MAX_SILENCE_MIN:
            raise ValueError(f"minutes must be a whole number from 1 to {MAX_SILENCE_MIN}")
        item = {"id": uuid.uuid4().hex, "node_id": data.get("node_id", ANY), "code": data.get("code", ANY),
                "until_s": now + minutes * 60, "reason": data.get("reason", "")}
        if not self._valid_silence(item):
            raise ValueError("the node, the code or the reason of the silence is not valid")
        self.drop_expired(now)
        if len(self.silences) >= MAX_SILENCES:
            raise ValueError("there are too many silences")
        self.silences.append(item)
        self.save()
        return item

    def remove_silence(self, identifier: str) -> bool:
        kept = [item for item in self.silences if item["id"] != identifier]
        if len(kept) == len(self.silences):
            return False
        self.silences = kept
        self.save()
        return True

    def drop_expired(self, now: float) -> None:
        self.silences = [item for item in self.silences if item["until_s"] > now]

    def silenced(self, node_id: str, code: str, now: float) -> bool:
        return any(item["node_id"] in (ANY, node_id) and item["code"] in (ANY, code) and item["until_s"] > now
                   for item in self.silences)

    def save(self) -> None:
        if self.path is None:
            return
        data = {"limits": self.limits, "retention_hours": self.retention_hours, "summary_days": self.summary_days,
                "silences": self.silences}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)
