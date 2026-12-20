"""NEXUSWAVE-MONITORING - tests of the alarm engine.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.alarms import AlarmEngine, Rule


class AlarmTest(unittest.TestCase):
    def test_life_cycle(self):
        engine = AlarmEngine([Rule("temperature", high=60)])
        self.assertIsNone(engine.update("n1", "temperature", 20))
        self.assertEqual(engine.update("n1", "temperature", 70).kind, "raised")
        self.assertIsNone(engine.update("n1", "temperature", 80))
        self.assertEqual(engine.acknowledge("n1", "temperature").kind, "acknowledged")
        self.assertIsNone(engine.acknowledge("n1", "temperature"))
        self.assertEqual(engine.update("n1", "temperature", 30).kind, "cleared")
        self.assertEqual(len(engine.history), 3)

    def test_unknown_metric_is_ignored(self):
        self.assertIsNone(AlarmEngine([]).update("n1", "other", 1))


if __name__ == "__main__":
    unittest.main()
