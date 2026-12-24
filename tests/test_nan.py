"""NEXUSWAVE-MONITORING - a non-finite reading is rejected and never clears an alarm.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.alarms import AlarmEngine, Rule
from nexuswave_monitoring.chain import ChainMonitor, parse_config

NAN = float("nan")


class NonFiniteReadingTest(unittest.TestCase):
    def test_nan_does_not_clear_an_active_alarm(self):
        engine = AlarmEngine([Rule("t", high=60)])
        engine.update("n", "t", 70)
        with self.assertRaises(ValueError):
            engine.update("n", "t", NAN)
        self.assertIn(("n", "t"), engine.active)
        self.assertEqual([event.kind for event in engine.history], ["raised"])

    def test_nan_with_a_low_limit_and_hysteresis_does_not_clear(self):
        engine = AlarmEngine([Rule("t", low=10, hysteresis=2)])
        engine.update("n", "t", 5)
        with self.assertRaises(ValueError):
            engine.update("n", "t", NAN)
        self.assertIn(("n", "t"), engine.active)

    def test_infinities_and_other_types_are_rejected_too(self):
        engine = AlarmEngine([Rule("t", high=60)])
        engine.update("n", "t", 70)
        for value in (float("inf"), float("-inf"), None, "10", True):
            with self.assertRaises(ValueError, msg=repr(value)):
                engine.update("n", "t", value)
        self.assertIn(("n", "t"), engine.active)
        self.assertEqual(len(engine.history), 1)

    def test_a_rejected_reading_creates_no_alarm(self):
        engine = AlarmEngine([Rule("t", high=60)])
        with self.assertRaises(ValueError):
            engine.update("n", "t", NAN)
        self.assertEqual(engine.active, {})

    def test_the_monitor_reading_path_rejects_nan(self):
        config = parse_config({"rules": [{"metric": "t", "high": 1}], "chain": {"status_severity": {"ok": 0}, "raise_above": 1}})
        monitor = ChainMonitor(config)
        monitor.ingest_reading("a", "t", 5)
        with self.assertRaises(ValueError):
            monitor.ingest_reading("a", "t", NAN)
        self.assertEqual(monitor.active_alarms(), [("a", "t", False)])


if __name__ == "__main__":
    unittest.main()
