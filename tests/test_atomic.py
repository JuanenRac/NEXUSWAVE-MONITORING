"""NEXUSWAVE-MONITORING - ingest_chain is all-or-nothing.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.chain import ChainMonitor, parse_config

SEVERITY = {"ok": 0, "unknown": 1, "degraded": 2, "fault": 3}


def make_monitor():
    return ChainMonitor(parse_config({"rules": [], "chain": {"status_severity": SEVERITY, "raise_above": 1}}))


def message(*stages):
    return {"chain_id": "c", "stages": [{"node_id": node, "status": status} for node, status in stages]}


class AtomicChainTest(unittest.TestCase):
    def snapshot(self, monitor):
        return dict(monitor.engine.active), list(monitor.engine.history)

    def test_an_unknown_status_in_a_later_stage_leaves_no_partial_state(self):
        monitor = make_monitor()
        monitor.ingest_chain(message(("a", "fault")))
        before = self.snapshot(monitor)
        with self.assertRaises(ValueError):
            monitor.ingest_chain(message(("a", "ok"), ("b", "fault"), ("c", "broken")))
        self.assertEqual(self.snapshot(monitor), before)

    def test_a_malformed_later_stage_leaves_no_partial_state(self):
        monitor = make_monitor()
        with self.assertRaises(KeyError):
            monitor.ingest_chain({"chain_id": "c", "stages": [{"node_id": "a", "status": "fault"}, {"status": "fault"}]})
        self.assertEqual(self.snapshot(monitor), ({}, []))

    def test_a_failure_while_applying_is_rolled_back(self):
        monitor = make_monitor()
        monitor.ingest_chain(message(("a", "fault")))
        before = self.snapshot(monitor)
        real = monitor.engine.update
        calls = []

        def flaky(node, metric, value):
            calls.append(node)
            if len(calls) == 3:
                raise RuntimeError("boom")
            return real(node, metric, value)

        monitor.engine.update = flaky
        with self.assertRaises(RuntimeError):
            monitor.ingest_chain(message(("a", "ok"), ("b", "fault"), ("c", "fault")))
        monitor.engine.update = real
        self.assertEqual(self.snapshot(monitor), before)

    def test_a_valid_message_still_applies_every_stage(self):
        monitor = make_monitor()
        events = monitor.ingest_chain(message(("a", "fault"), ("b", "degraded"), ("c", "ok")))
        self.assertEqual([event.node_id for event in events], ["c/a", "c/b"])
        self.assertEqual([node for node, _, _ in monitor.active_alarms()], ["c/a", "c/b"])


if __name__ == "__main__":
    unittest.main()
