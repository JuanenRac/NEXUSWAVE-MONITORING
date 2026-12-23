"""NEXUSWAVE-MONITORING - settings that must not be read in silence.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.chain import parse_config

GOOD = {"rules": [{"metric": "temperature", "high": 60}],
        "chain": {"status_severity": {"ok": 0, "fault": 3}, "raise_above": 1}}


def changed(**parts):
    data = copy.deepcopy(GOOD)
    data.update(parts)
    return data


class StrictConfigTest(unittest.TestCase):
    def test_the_base_configuration_is_accepted(self):
        self.assertEqual(parse_config(GOOD).history_size, 1000)

    def test_mistyped_names_are_refused(self):
        cases = [changed(rule=[]),
                 changed(rules=[{"metric": "t", "high": 1, "histeresis": 3}]),
                 changed(chain={**GOOD["chain"], "history": 5}),
                 changed(rules=["temperature"]),
                 changed(chain=[])]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_config(data)

    def test_a_second_rule_for_a_metric_is_refused(self):
        with self.assertRaises(ValueError):
            parse_config(changed(rules=[{"metric": "t", "high": 1}, {"metric": "t", "high": 2}]))

    def test_whole_numbers_are_required(self):
        for value in (True, "x", "-1", 1.5, -1, None):
            for chain in ({**GOOD["chain"], "raise_above": value},
                          {**GOOD["chain"], "status_severity": {"ok": value}},
                          {**GOOD["chain"], "history_size": value}):
                with self.subTest(chain=chain), self.assertRaises(ValueError):
                    parse_config(changed(chain=chain))

    def test_a_history_of_nothing_is_refused(self):
        with self.assertRaises(ValueError):
            parse_config(changed(chain={**GOOD["chain"], "history_size": 0}))


if __name__ == "__main__":
    unittest.main()
