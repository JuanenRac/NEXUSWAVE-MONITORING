"""NEXUSWAVE-MONITORING - tests of the delays of the rules and of the event file.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.alarms import AlarmEngine, Event, Rule
from nexuswave_monitoring.chain import parse_config
from nexuswave_monitoring.store import EventStore


class DelayTest(unittest.TestCase):
    def engine(self):
        return AlarmEngine([Rule("temperature", high=60, raise_after_s=10, clear_after_s=5)])

    def test_raise_and_clear_wait_their_time(self):
        engine = self.engine()
        self.assertIsNone(engine.update("a", "temperature", 70, now=100))
        self.assertIsNone(engine.update("a", "temperature", 70, now=109.9))
        event = engine.update("a", "temperature", 70, now=110)
        self.assertEqual((event.kind, event.at), ("raised", 110))
        self.assertIsNone(engine.update("a", "temperature", 20, now=120))
        self.assertEqual(engine.update("a", "temperature", 20, now=125).kind, "cleared")

    def test_a_reading_that_goes_back_starts_the_wait_again(self):
        engine = self.engine()
        engine.update("a", "temperature", 70, now=0)
        engine.update("a", "temperature", 20, now=8)
        self.assertIsNone(engine.update("a", "temperature", 70, now=12))
        self.assertIsNone(engine.update("a", "temperature", 70, now=21))
        self.assertEqual(engine.update("a", "temperature", 70, now=22).kind, "raised")

    def test_each_node_waits_on_its_own(self):
        engine = self.engine()
        engine.update("a", "temperature", 70, now=0)
        self.assertIsNone(engine.update("b", "temperature", 70, now=10))
        self.assertEqual(engine.update("a", "temperature", 70, now=10).node_id, "a")

    def test_a_delay_needs_a_finite_time(self):
        for now in (None, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.engine().update("a", "temperature", 70, now=now)

    def test_configuration(self):
        chain = {"status_severity": {"ok": 0}, "raise_above": 0}
        rule = {"metric": "temperature", "high": 60, "raise_after_s": 3}
        self.assertEqual(parse_config({"rules": [rule], "chain": chain}).rules[0].raise_after_s, 3.0)
        for bad in (-1, True, "3", float("nan")):
            with self.assertRaises(ValueError):
                parse_config({"rules": [{**rule, "clear_after_s": bad}], "chain": chain})


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "events.jsonl"

    def event(self, at):
        return Event("a", "temperature", "raised", 70.0, at)

    def test_events_survive_a_restart(self):
        EventStore(self.path).append(self.event(1))
        EventStore(self.path).append(Event("a", "temperature", "acknowledged"))
        self.assertEqual([e.kind for e in EventStore(self.path).load()], ["raised", "acknowledged"])

    def test_limit_by_number_rewrites_the_file(self):
        store = EventStore(self.path, max_events=3)
        for at in range(7):
            store.append(self.event(at))
        self.assertEqual([e.at for e in store.load()], [4, 5, 6])
        self.assertEqual(len(self.path.read_text(encoding="utf-8").splitlines()), 3)
        self.assertFalse(self.path.with_name("events.jsonl.tmp").exists())

    def test_limit_by_age(self):
        store = EventStore(self.path, max_age_s=10)
        store.append(self.event(0))
        store.append(self.event(95))
        self.assertEqual([e.at for e in store.load(now=100)], [95])
        self.assertEqual(len(store.load()), 2)

    def test_a_cut_line_is_skipped_and_the_next_one_is_kept(self):
        EventStore(self.path).append(self.event(1))
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write('{"node_id": "a", "met')
        store = EventStore(self.path)
        store.append(self.event(2))
        self.assertEqual([e.at for e in store.load()], [1, 2])
        self.assertEqual(store.skipped, 1)

    def test_bad_limits_and_events_are_refused(self):
        for limits in ({"max_events": 0}, {"max_age_s": 0}):
            with self.assertRaises(ValueError):
                EventStore(self.path, **limits)
        with self.assertRaises(ValueError):
            EventStore(self.path).append(Event("a", "m", "other"))
        self.assertEqual(EventStore(self.path).load(), [])


if __name__ == "__main__":
    unittest.main()
