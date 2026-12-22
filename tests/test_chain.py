"""NEXUSWAVE-MONITORING - tests of the chain alarm rules and of the hysteresis.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.alarms import AlarmEngine, Rule
from nexuswave_monitoring.chain import ChainMonitor, load_config, parse_config


def chain(*statuses):
    stages = [{"node_id": f"n{i}", "role": "ip-mpx", "status": status} for i, status in enumerate(statuses)]
    return {"chain_id": "fm-main", "stages": stages}


def config(**changes):
    data = {"rules": [{"metric": "temperature", "high": 60, "hysteresis": 3}],
            "chain": {"status_severity": {"ok": 0, "unknown": 1, "degraded": 2, "fault": 3}, "raise_above": 1}}
    data.update(changes)
    return parse_config(data)


class HysteresisTest(unittest.TestCase):
    def test_clears_only_with_margin(self):
        engine = AlarmEngine([Rule("temperature", high=60, hysteresis=3)])
        self.assertEqual(engine.update("n1", "temperature", 61).kind, "raised")
        self.assertIsNone(engine.update("n1", "temperature", 58))
        self.assertIsNone(engine.update("n1", "temperature", 57.5))
        self.assertEqual(engine.update("n1", "temperature", 57).kind, "cleared")

    def test_low_limit_with_margin(self):
        engine = AlarmEngine([Rule("buffer", low=0.2, hysteresis=0.05)])
        self.assertEqual(engine.update("n1", "buffer", 0.1).kind, "raised")
        self.assertIsNone(engine.update("n1", "buffer", 0.22))
        self.assertEqual(engine.update("n1", "buffer", 0.26).kind, "cleared")

    def test_no_margin_to_raise(self):
        engine = AlarmEngine([Rule("temperature", high=60, hysteresis=3)])
        self.assertIsNone(engine.update("n1", "temperature", 60))
        self.assertIsNone(engine.update("n1", "temperature", 58))

    def test_default_behaviour_is_unchanged(self):
        self.assertFalse(Rule("t", high=60).breached(60))
        self.assertTrue(Rule("t", high=60).breached(60.1, active=True))
        self.assertFalse(Rule("t", high=60).breached(60, active=True))


class ChainMonitorTest(unittest.TestCase):
    def test_degraded_stage_raises_and_recovers(self):
        monitor = ChainMonitor(config())
        self.assertEqual(monitor.ingest_chain(chain("ok", "ok")), [])
        events = monitor.ingest_chain(chain("ok", "degraded"))
        self.assertEqual([(e.node_id, e.kind) for e in events], [("fm-main/n1", "raised")])
        self.assertEqual(monitor.ingest_chain(chain("ok", "fault")), [])
        self.assertEqual(monitor.active_alarms(), [("fm-main/n1", "chain_stage_severity", False)])
        events = monitor.ingest_chain(chain("ok", "ok"))
        self.assertEqual([e.kind for e in events], ["cleared"])
        self.assertEqual(monitor.active_alarms(), [])

    def test_unknown_does_not_raise_with_the_default_threshold(self):
        self.assertEqual(ChainMonitor(config()).ingest_chain(chain("unknown")), [])

    def test_threshold_comes_from_the_configuration(self):
        strict = config(chain={"status_severity": {"ok": 0, "unknown": 1, "degraded": 2, "fault": 3}, "raise_above": 0})
        events = ChainMonitor(strict).ingest_chain(chain("unknown", "ok"))
        self.assertEqual([e.node_id for e in events], ["fm-main/n0"])

    def test_every_stage_has_its_own_alarm(self):
        monitor = ChainMonitor(config())
        events = monitor.ingest_chain(chain("fault", "degraded", "ok"))
        self.assertEqual([e.node_id for e in events], ["fm-main/n0", "fm-main/n1"])

    def test_unknown_status_is_refused(self):
        with self.assertRaises(ValueError):
            ChainMonitor(config()).ingest_chain(chain("broken"))

    def test_readings_use_the_threshold_rules(self):
        monitor = ChainMonitor(config())
        self.assertEqual(monitor.ingest_reading("mpx-1", "temperature", 70).kind, "raised")
        self.assertEqual(monitor.ingest_reading("mpx-1", "temperature", 50).kind, "cleared")
        self.assertIsNone(monitor.ingest_reading("mpx-1", "other", 1))

    def test_chain_metric_is_reserved(self):
        with self.assertRaises(ValueError):
            ChainMonitor(config()).ingest_reading("mpx-1", "chain_stage_severity", 3)


class ConfigTest(unittest.TestCase):
    def test_shipped_configuration_loads(self):
        loaded = load_config(ROOT / "config" / "monitoring.json")
        self.assertEqual([rule.metric for rule in loaded.rules], ["temperature", "peak_level", "buffer_fill"])
        self.assertEqual(loaded.severity["fault"], 3)

    def test_rule_without_limit_is_refused(self):
        with self.assertRaises(ValueError):
            config(rules=[{"metric": "x"}])

    def test_negative_hysteresis_is_refused(self):
        with self.assertRaises(ValueError):
            config(rules=[{"metric": "x", "high": 1, "hysteresis": -1}])

    def test_reserved_metric_is_refused_in_rules(self):
        with self.assertRaises(ValueError):
            config(rules=[{"metric": "chain_stage_severity", "high": 1}])


if __name__ == "__main__":
    unittest.main()
