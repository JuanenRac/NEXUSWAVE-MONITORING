"""NEXUSWAVE-MONITORING - tests of limits and failures of the alarm engine and of the configuration.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.alarms import AlarmEngine, Rule
from nexuswave_monitoring.chain import ChainMonitor, load_config, parse_config

SEVERITY = {"ok": 0, "unknown": 1, "degraded": 2, "fault": 3}


def make_config(**changes):
    data = {"rules": [], "chain": {"status_severity": SEVERITY, "raise_above": 1}}
    data.update(changes)
    return parse_config(data)


def one_stage(status, node="n0", chain_id="c"):
    return {"chain_id": chain_id, "stages": [{"node_id": node, "status": status}]}


class RuleLimitsTest(unittest.TestCase):
    def test_limits_are_exclusive_when_raising(self):
        rule = Rule("t", low=10, high=60)
        self.assertFalse(rule.breached(10))
        self.assertFalse(rule.breached(60))
        self.assertTrue(rule.breached(9.999))
        self.assertTrue(rule.breached(60.001))

    def test_a_rule_with_both_limits_checks_each_side(self):
        engine = AlarmEngine([Rule("buffer", low=0.2, high=0.9)])
        self.assertEqual(engine.update("n", "buffer", 0.1).kind, "raised")
        self.assertEqual(engine.update("n", "buffer", 0.5).kind, "cleared")
        self.assertEqual(engine.update("n", "buffer", 0.95).kind, "raised")

    def test_hysteresis_boundary_clears_exactly_at_the_margin(self):
        rule = Rule("t", high=60, hysteresis=3)
        self.assertTrue(rule.breached(57.001, active=True))
        self.assertFalse(rule.breached(57, active=True))

    def test_a_wide_hysteresis_on_both_limits_never_clears_inside_the_band(self):
        rule = Rule("t", low=10, high=12, hysteresis=2)
        self.assertTrue(rule.breached(11, active=True))

    def test_a_rule_without_limits_never_breaches(self):
        self.assertFalse(Rule("t").breached(1e9))
        self.assertFalse(Rule("t").breached(-1e9, active=True))

    def test_infinite_values_breach_the_limits(self):
        self.assertTrue(Rule("t", high=60).breached(float("inf")))
        self.assertTrue(Rule("t", low=0).breached(float("-inf")))


class EngineLifeCycleTest(unittest.TestCase):
    def test_a_raised_alarm_can_be_raised_again_after_it_clears(self):
        engine = AlarmEngine([Rule("t", high=60)])
        kinds = [engine.update("n", "t", value).kind for value in (70, 10, 70)]
        self.assertEqual(kinds, ["raised", "cleared", "raised"])

    def test_the_acknowledgement_is_lost_when_the_alarm_clears(self):
        engine = AlarmEngine([Rule("t", high=60)])
        engine.update("n", "t", 70)
        engine.acknowledge("n", "t")
        engine.update("n", "t", 10)
        engine.update("n", "t", 70)
        self.assertEqual(engine.active[("n", "t")], False)
        self.assertEqual(engine.acknowledge("n", "t").kind, "acknowledged")

    def test_acknowledging_something_that_is_not_active_does_nothing(self):
        engine = AlarmEngine([Rule("t", high=60)])
        self.assertIsNone(engine.acknowledge("n", "t"))
        self.assertIsNone(engine.acknowledge("n", "unknown-metric"))
        self.assertEqual(len(engine.history), 0)

    def test_nodes_and_metrics_are_independent(self):
        engine = AlarmEngine([Rule("t", high=60), Rule("p", high=1)])
        engine.update("a", "t", 70)
        self.assertIsNone(engine.update("b", "t", 20))
        self.assertEqual(engine.update("b", "p", 2).kind, "raised")
        self.assertEqual(engine.update("a", "t", 20).kind, "cleared")
        self.assertEqual(set(engine.active), {("b", "p")})

    def test_the_history_keeps_only_the_newest_events(self):
        engine = AlarmEngine([Rule("t", high=60)], history_size=3)
        for value in (70, 10, 70, 10, 70):
            engine.update("n", "t", value)
        self.assertEqual([event.kind for event in engine.history], ["raised", "cleared", "raised"])
        self.assertEqual(engine.history[0].value, 70)
        self.assertEqual(engine.history[1].value, 10)

    def test_a_history_of_size_zero_keeps_nothing_but_still_reports_the_event(self):
        engine = AlarmEngine([Rule("t", high=60)], history_size=0)
        self.assertEqual(engine.update("n", "t", 70).kind, "raised")
        self.assertEqual(len(engine.history), 0)

    def test_acknowledged_events_carry_no_value(self):
        engine = AlarmEngine([Rule("t", high=60)])
        engine.update("n", "t", 70)
        self.assertIsNone(engine.acknowledge("n", "t").value)

    def test_the_last_rule_of_a_metric_wins(self):
        engine = AlarmEngine([Rule("t", high=10), Rule("t", high=100)])
        self.assertIsNone(engine.update("n", "t", 50))


class ChainFailuresTest(unittest.TestCase):
    def test_a_message_without_its_fields_is_a_key_error(self):
        monitor = ChainMonitor(make_config())
        for message in ({}, {"chain_id": "c"}, {"chain_id": "c", "stages": [{"node_id": "n"}]}, {"chain_id": "c", "stages": [{"status": "ok"}]}):
            with self.assertRaises(KeyError, msg=message):
                monitor.ingest_chain(message)

    def test_a_message_without_stages_changes_nothing(self):
        monitor = ChainMonitor(make_config())
        self.assertEqual(monitor.ingest_chain({"chain_id": "c", "stages": []}), [])
        self.assertEqual(monitor.active_alarms(), [])

    def test_the_status_names_are_case_sensitive(self):
        with self.assertRaises(ValueError):
            ChainMonitor(make_config()).ingest_chain(one_stage("OK"))

    def test_the_same_node_in_two_chains_has_two_alarms(self):
        monitor = ChainMonitor(make_config())
        monitor.ingest_chain(one_stage("fault", chain_id="a"))
        monitor.ingest_chain(one_stage("fault", chain_id="b"))
        self.assertEqual([node for node, _, _ in monitor.active_alarms()], ["a/n0", "b/n0"])

    def test_a_repeated_message_raises_only_once(self):
        monitor = ChainMonitor(make_config())
        self.assertEqual(len(monitor.ingest_chain(one_stage("fault"))), 1)
        self.assertEqual(monitor.ingest_chain(one_stage("fault")), [])
        self.assertEqual(len(monitor.engine.history), 1)

    def test_raise_above_at_the_top_never_raises(self):
        monitor = ChainMonitor(make_config(chain={"status_severity": SEVERITY, "raise_above": 3}))
        self.assertEqual(monitor.ingest_chain(one_stage("fault")), [])

    def test_active_alarms_are_sorted_and_show_the_acknowledgement(self):
        monitor = ChainMonitor(make_config(rules=[{"metric": "t", "high": 1}]))
        monitor.ingest_reading("z", "t", 5)
        monitor.ingest_reading("a", "t", 5)
        monitor.engine.acknowledge("z", "t")
        self.assertEqual(monitor.active_alarms(), [("a", "t", False), ("z", "t", True)])

    def test_a_reading_for_a_metric_without_rule_is_ignored(self):
        self.assertIsNone(ChainMonitor(make_config()).ingest_reading("n", "nothing", 1e9))


class ConfigFailuresTest(unittest.TestCase):
    def test_missing_sections_are_key_errors(self):
        with self.assertRaises(KeyError):
            parse_config({"rules": []})
        with self.assertRaises(KeyError):
            parse_config({"chain": {"status_severity": SEVERITY, "raise_above": 1}})
        with self.assertRaises(KeyError):
            parse_config({"rules": [], "chain": {"status_severity": SEVERITY}})
        with self.assertRaises(KeyError):
            parse_config({"rules": [{"high": 1}], "chain": {"status_severity": SEVERITY, "raise_above": 1}})

    def test_values_that_are_not_numbers_are_refused(self):
        with self.assertRaises(ValueError):
            make_config(chain={"status_severity": {"ok": "high"}, "raise_above": 1})
        with self.assertRaises(ValueError):
            make_config(chain={"status_severity": SEVERITY, "raise_above": "x"})
        with self.assertRaises(ValueError):
            make_config(rules=[{"metric": "x", "high": 1, "hysteresis": "wide"}])

    def test_defaults(self):
        config = make_config()
        self.assertEqual(config.history_size, 1000)
        self.assertEqual(make_config(rules=[{"metric": "x", "high": 1}]).rules[0].hysteresis, 0.0)

    def test_numbers_written_as_text_are_converted(self):
        config = make_config(chain={"status_severity": {"ok": "0", "fault": 3.0}, "raise_above": "1", "history_size": "5"})
        self.assertEqual(config.severity, {"ok": 0, "fault": 3})
        self.assertEqual((config.raise_above, config.history_size), (1, 5))

    def test_a_zero_limit_is_a_limit(self):
        self.assertEqual(make_config(rules=[{"metric": "x", "low": 0}]).rules[0].low, 0)

    def test_load_config_reads_a_file_and_refuses_bad_files(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder) / "good.json"
            good.write_text(json.dumps({"rules": [], "chain": {"status_severity": SEVERITY, "raise_above": 2}}), encoding="utf-8")
            self.assertEqual(load_config(good).raise_above, 2)
            broken = Path(folder) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                load_config(broken)
            with self.assertRaises(FileNotFoundError):
                load_config(Path(folder) / "missing.json")

    def test_the_shipped_configuration_is_consistent(self):
        config = load_config(ROOT / "config" / "monitoring.json")
        self.assertIn(config.raise_above, config.severity.values())
        self.assertEqual(config.severity["ok"], min(config.severity.values()))
        for rule in config.rules:
            self.assertTrue(rule.low is not None or rule.high is not None)
            if rule.low is not None and rule.high is not None:
                self.assertLess(rule.low, rule.high)
                self.assertLess(2 * rule.hysteresis, rule.high - rule.low)


if __name__ == "__main__":
    unittest.main()
