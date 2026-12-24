"""NEXUSWAVE-MONITORING - history, reports, changeable limits and silences.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import contextlib
import copy
import csv
import io
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.history import CSV_COLUMNS, History, HistoryConfig, load_history_config, report_csv
from nexuswave_monitoring.service import CONFIG_FILE
from nexuswave_monitoring.settings import Settings
from nexuswave_monitoring.station import Station

BASE = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
NOON = datetime(2026, 3, 10, 12, tzinfo=UTC).timestamp()


def telemetry(node="mpx-1", simulated=False, **metrics):
    return {"msg_type": "audio.mpx.status", "source": node,
            "payload": {"node_id": node, "metrics": metrics, **({"simulated": True} if simulated else {})}}


class HistoryTest(unittest.TestCase):
    def test_shipped_settings_keep_a_day_at_least(self):
        self.assertEqual(load_history_config().retention_hours, 24)

    def test_wrong_history_settings_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.json"
            good = {"retention_hours": 24, "step_s": 10, "summary_days": 400, "max_points": 100000}
            for change in ({"retention_hours": 23}, {"step_s": 0}, {"summary_days": True}, {"other": 1}):
                path.write_text(json.dumps({**good, **change}), encoding="utf-8")
                with self.assertRaises(ValueError, msg=str(change)):
                    load_history_config(path)

    def test_points_keep_the_range_of_each_step_and_say_when_simulated(self):
        history = History(None, HistoryConfig())
        for offset, value in ((0, 1.0), (1, 5.0), (2, 3.0), (20, 7.0)):
            history.add("mpx-1", "level_dbfs", value, offset == 20, NOON + offset)
        points = history.query("mpx-1", "level_dbfs", 1, NOON + 30)["points"]
        self.assertEqual([(p["min"], p["mean"], p["max"], p["count"], p["simulated"]) for p in points],
                         [(1.0, 3.0, 5.0, 3, False), (7.0, 7.0, 7.0, 1, True)])
        history.close()

    def test_bad_names_and_values_are_left_out(self):
        history = History(None, HistoryConfig())
        for node, metric, value in (("MPX", "level", 1.0), ("mpx-1", "=cmd", 1.0), ("mpx-1", "level", float("inf"))):
            history.add(node, metric, value, False, NOON)
        self.assertEqual(history.index(), [])
        history.close()

    def test_old_points_are_dropped_and_the_day_summary_stays(self):
        history = History(None, HistoryConfig())
        history.add("mpx-1", "temperature", 40.0, False, NOON)
        history.prune(NOON + 25 * 3600, True)
        self.assertEqual(history.db.execute("SELECT count(*) FROM points").fetchone()[0], 0)
        self.assertEqual(history.report("day", "2026-03-10", NOON + 25 * 3600)["readings"][0]["count"], 1)
        history.prune(NOON + 401 * 86400, True)
        self.assertEqual(history.report("day", "2026-03-10", NOON + 401 * 86400)["readings"], [])
        history.close()

    def test_daily_and_monthly_report(self):
        history = History(None, HistoryConfig())
        history.add("mpx-1", "temperature", 40.0, False, NOON)
        history.add("mpx-1", "temperature", 62.0, True, NOON + 86400)
        history.alarm("mpx-1", "temperature_high", "warning", True, NOON + 86400)
        history.alarm("mpx-1", "temperature_high", "warning", True, NOON + 86400 + 1)  # sent again: one alarm
        history.alarm("mpx-1", "temperature_high", "warning", False, NOON + 86400 + 90)
        now = NOON + 40 * 86400
        day = history.report("day", "2026-03-11", now)
        self.assertEqual((day["readings"][0]["max"], day["alarms"][0]["raised"], day["alarms"][0]["active_s"]), (62.0, 1, 90.0))
        self.assertTrue(day["complete"] and day["simulated"])
        month = history.report("month", "2026-03", now)
        self.assertEqual((month["readings"][0]["count"], month["readings"][0]["mean"], len(month["days"])), (2, 51.0, 2))
        rows = list(csv.DictReader(io.StringIO(report_csv(month))))
        self.assertEqual(sorted({row["type"] for row in rows}), ["alarm", "day", "reading"])
        self.assertEqual(tuple(rows[0]), CSV_COLUMNS)
        for period, text in (("day", "2026-13-01"), ("month", "2026-3"), ("year", "2026"), ("day", "1999-01-01")):
            with self.assertRaises(ValueError, msg=text):
                history.report(period, text, now)
        history.close()

    def test_it_survives_a_restart_and_a_damaged_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.sqlite"
            history = History(path, HistoryConfig())
            history.add("mpx-1", "temperature", 40.0, False, NOON)
            history.alarm("mpx-1", "telemetry_lost", "critical", True, NOON)
            history.close()
            history = History(path, HistoryConfig())
            self.assertEqual(history.index(), [{"node_id": "mpx-1", "metric": "temperature"}])
            self.assertIsNotNone(history.log()[0]["ended_s"])
            history.close()
            path.write_bytes(b"not a database" * 100)
            history = History(path, HistoryConfig())
            self.assertIsNotNone(history.set_aside)
            self.assertTrue(history.set_aside.is_file())
            history.close()


class SettingsTest(unittest.TestCase):
    def test_changes_are_kept_and_only_differences_are_written(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(BASE, HistoryConfig(), path)
            settings.change({"limits": {"temperature_high": {"value": 70, "hysteresis": 3}, "rds_low": {"enabled": False}}})
            settings.change({"limits": {"temperature_high": {"raise_after_s": 5}}, "retention_hours": 48})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["limits"],
                             {"temperature_high": {"value": 70, "raise_after_s": 5}, "rds_low": {"enabled": False}})
            again = Settings(BASE, HistoryConfig(), path)
            limits = {limit.code: limit for limit in again.config.limits}
            self.assertEqual(limits["temperature_high"].rule.high, 70)
            self.assertNotIn("rds_low", limits)
            self.assertEqual(again.retention_hours, 48)

    def test_a_wrong_change_changes_nothing(self):
        settings = Settings(BASE, HistoryConfig())
        before = copy.deepcopy(settings.table())
        for change in ({}, {"other": 1}, {"limits": {"nope": {"value": 1}}}, {"limits": {"rds_low": {"code": "x"}}},
                       {"limits": {"rds_low": {"value": float("nan")}}}, {"limits": {"rds_low": {"hysteresis": -1}}},
                       {"limits": {"rds_low": 3}}, {"retention_hours": 1},
                       {"limits": {"rds_low": {"value": 2}}, "summary_days": 0}):
            with self.assertRaises(ValueError, msg=str(change)):
                settings.change(change)
        self.assertEqual(settings.table(), before)

    def test_silences_expire_and_are_checked(self):
        settings = Settings(BASE, HistoryConfig())
        item = settings.add_silence({"node_id": "mpx-1", "code": "rds_low", "minutes": 2}, NOON)
        self.assertTrue(settings.silenced("mpx-1", "rds_low", NOON + 60))
        self.assertFalse(settings.silenced("mpx-2", "rds_low", NOON + 60))
        self.assertFalse(settings.silenced("mpx-1", "rds_low", NOON + 121))
        self.assertTrue(settings.remove_silence(item["id"]))
        for wrong in ({"minutes": 0}, {"minutes": 1.5}, {"minutes": 10081}, {"minutes": 5, "code": "nope"},
                      {"minutes": 5, "node_id": "A B"}, {"minutes": 5, "reason": "x\ny"}, {"minutes": 5, "other": 1}):
            with self.assertRaises(ValueError, msg=str(wrong)):
                settings.add_silence(wrong, NOON)


class StationTest(unittest.TestCase):
    def test_a_history_that_cannot_be_opened_does_not_stop_the_alarms(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "history.sqlite").mkdir()
            with contextlib.redirect_stderr(io.StringIO()) as said:
                station = Station(BASE, HistoryConfig(), Path(folder))
            self.assertIn("in memory only", said.getvalue())
            self.assertTrue((Path(folder) / "history.sqlite").is_dir())
            station.service.telemetry(telemetry(temperature=70), NOON)
            self.assertEqual(len(station.service.pending), 1)
            station.close()

    def test_a_silenced_alarm_is_recorded_but_not_sent_until_the_silence_ends(self):
        station = Station(BASE, HistoryConfig())
        service = station.service
        station.settings.add_silence({"minutes": 1}, NOON)
        service.telemetry(telemetry(simulated=True, temperature=70), NOON)
        station.keep(service.events, NOON)
        self.assertEqual(list(service.pending), [])
        self.assertTrue(station.status(NOON)["active"][0]["silenced"])
        self.assertTrue(station.history.log()[0]["silenced"] and station.history.log()[0]["simulated"])
        service.tick(NOON)
        service.telemetry(telemetry(temperature=70), NOON + 62)
        service.tick(NOON + 62)
        self.assertEqual([m["payload"]["code"] for m in service.pending], ["temperature_high"])
        station.close()

    def test_a_limit_switched_off_clears_its_alarm_and_a_new_value_applies(self):
        station = Station(BASE, HistoryConfig())
        service = station.service
        service.telemetry(telemetry(temperature=70), NOON)
        service.pending.clear()
        station.change_settings({"limits": {"temperature_high": {"enabled": False}}}, NOON + 1)
        self.assertEqual([(m["payload"]["code"], m["payload"]["active"]) for m in service.pending], [("temperature_high", False)])
        self.assertEqual(service.active(), set())
        service.pending.clear()
        station.change_settings({"limits": {"temperature_high": {"enabled": True, "value": 90}}}, NOON + 2)
        service.telemetry(telemetry(temperature=80), NOON + 3)
        self.assertEqual(list(service.pending), [])
        station.close()


if __name__ == "__main__":
    unittest.main()
