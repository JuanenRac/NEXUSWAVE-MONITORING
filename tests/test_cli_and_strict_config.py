"""NEXUSWAVE-MONITORING - command line and strict limits of the configuration.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import contextlib
import io
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.chain import parse_config
from nexuswave_monitoring.cli import main

SEVERITY = {"ok": 0, "fault": 3}


def config_with(rule):
    return parse_config({"rules": [rule], "chain": {"status_severity": SEVERITY, "raise_above": 1}})


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


class CommandLineTest(unittest.TestCase):
    def test_raise_and_clear_are_printed(self):
        code, out, _ = run("--high", "5", "1", "7", "7", "3")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["raised: 7.0", "cleared: 3.0"])

    def test_a_value_equal_to_the_limit_does_not_raise(self):
        self.assertEqual(run("--high", "5", "5")[1], "")

    def test_negative_numbers_are_accepted(self):
        code, out, _ = run("--high", "-2", "-3", "-1")
        self.assertEqual((code, out), (0, "raised: -1.0\n"))

    def test_non_finite_readings_are_refused_with_a_usage_error(self):
        for bad in ("nan", "inf"):
            code, out, err = run("--high", "5", "1", bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(out, "", bad)
            self.assertIn("not a finite number", err, bad)
        # "-inf" is read by the parser as an option, so it is refused as well, with another message.
        self.assertEqual(run("--high", "5", "1", "-inf")[0], 2)

    def test_a_non_finite_limit_is_refused(self):
        for bad in ("nan", "inf"):
            self.assertEqual(run("--high", bad, "1")[0], 2, bad)

    def test_text_and_missing_arguments_are_usage_errors(self):
        self.assertEqual(run("--high", "5", "abc")[0], 2)
        self.assertEqual(run("--high", "5")[0], 2)
        self.assertEqual(run("1", "2")[0], 2)

    def test_python_m_runs_the_command(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["nexuswave_monitoring", "--high", "1", "2"]):
            with contextlib.redirect_stdout(out):
                with self.assertRaises(SystemExit) as caught:
                    runpy.run_module("nexuswave_monitoring", run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(out.getvalue(), "raised: 2.0\n")


class StrictLimitsTest(unittest.TestCase):
    def test_limits_must_be_finite_numbers(self):
        for key in ("low", "high"):
            for bad in (float("nan"), float("inf"), float("-inf"), True, False, "60", [1], {}):
                with self.assertRaises(ValueError, msg=f"{key}={bad!r}"):
                    config_with({"metric": "x", key: bad})

    def test_good_limits_are_kept_as_they_are(self):
        rule = config_with({"metric": "x", "low": 0, "high": 2.5, "hysteresis": 0}).rules[0]
        self.assertEqual((rule.low, rule.high, rule.hysteresis), (0, 2.5, 0.0))

    def test_a_null_limit_is_no_limit(self):
        rule = config_with({"metric": "x", "low": None, "high": 1}).rules[0]
        self.assertIsNone(rule.low)

    def test_hysteresis_must_be_finite_and_not_a_boolean(self):
        for bad in (float("nan"), float("inf"), True, False):
            with self.assertRaises(ValueError, msg=repr(bad)):
                config_with({"metric": "x", "high": 1, "hysteresis": bad})

    def test_negative_hysteresis_is_still_refused(self):
        with self.assertRaises(ValueError):
            config_with({"metric": "x", "high": 1, "hysteresis": -0.1})


if __name__ == "__main__":
    unittest.main()
