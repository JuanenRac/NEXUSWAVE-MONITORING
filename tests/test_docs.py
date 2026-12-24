"""NEXUSWAVE-MONITORING - the documentation stays in step with the code.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring.chain import RULE_KEYS
from nexuswave_monitoring.history import RANGES
from nexuswave_monitoring.mqtt import KEYS as MQTT_KEYS
from nexuswave_monitoring.web import KEYS as WEB_KEYS

DOCS = ROOT / "docs"


class DocumentationTest(unittest.TestCase):
    def test_every_setting_of_a_rule_is_documented(self):
        text = (DOCS / "CONFIGURATION.md").read_text(encoding="utf-8")
        for name in sorted(RULE_KEYS | {"status_severity", "raise_above", "history_size"}):
            with self.subTest(name):
                self.assertIn(f"`{name}`", text)

    def test_every_setting_of_the_mqtt_input_is_documented(self):
        text = (DOCS / "CONFIGURATION.md").read_text(encoding="utf-8")
        for name in sorted(MQTT_KEYS):
            with self.subTest(name):
                self.assertIn(f"| `{name}` |", text)

    def test_every_setting_of_the_history_and_the_web_page_is_documented(self):
        text = (DOCS / "CONFIGURATION.md").read_text(encoding="utf-8")
        for name in sorted(set(RANGES) | WEB_KEYS):
            with self.subTest(name):
                self.assertIn(f"| `{name}` |", text)

    def test_links_between_documents_resolve(self):
        for path in DOCS.glob("*.md"):
            for target in re.findall(r"\]\(([^)#:]+)\)", path.read_text(encoding="utf-8")):
                with self.subTest(f"{path.name} -> {target}"):
                    self.assertTrue((path.parent / target).is_file())


if __name__ == "__main__":
    unittest.main()
