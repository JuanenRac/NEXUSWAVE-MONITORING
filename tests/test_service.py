"""NEXUSWAVE-MONITORING - the service: deviation, pilot, silence, lost data, delivery and report.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import run
from nexuswave_monitoring.cli import main
from nexuswave_monitoring.link import ServerLink
from nexuswave_monitoring.service import CONFIG_FILE, LOST_CODE, MonitorService, load_service_config, parse_service_config

CONFIG = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
CATALOGUE = json.loads((ROOT / "tests" / "alarm_codes.json").read_text(encoding="utf-8"))


def telemetry(node="mpx-1", stamp=0, **metrics):
    return {"msg_type": "audio.mpx.status", "timestamp_ms": stamp, "source": node, "payload": {"node_id": node, "metrics": metrics}}


def sent(service):
    out = [(m["payload"]["code"], m["payload"]["active"]) for m in service.pending]
    service.pending.clear()
    return out


class ConfigTest(unittest.TestCase):
    def test_every_code_is_in_the_catalogue_with_the_same_severity(self):
        config = load_service_config()
        for limit in config.limits:
            self.assertEqual(CATALOGUE[limit.code]["severity"], limit.severity, limit.code)
        self.assertEqual(CATALOGUE[LOST_CODE]["severity"], "critical")

    def test_wrong_settings_are_refused(self):
        def broken(change):
            data = copy.deepcopy(CONFIG)
            change(data)
            return data

        for change in (lambda d: d.pop("limits"), lambda d: d.update(other=1), lambda d: d.update(resend_after_s=0),
                       lambda d: d["limits"].append(d["limits"][0]), lambda d: d["limits"][0].update(above=1),
                       lambda d: d["limits"][0].update(severity="bad"), lambda d: d["limits"][0].update(below=float("nan")),
                       lambda d: d["limits"][0].update(hysteresis=-1), lambda d: d["limits"][0].update(typo=1),
                       lambda d: d["limits"][0].update(code=LOST_CODE)):
            with self.assertRaises(ValueError):
                parse_service_config(broken(change))


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.service = MonitorService(load_service_config())

    def test_silence_must_last_before_it_is_an_alarm(self):
        for second in range(10):
            self.service.telemetry(telemetry(level_dbfs=-70), second)
        self.assertEqual(sent(self.service), [])
        self.service.telemetry(telemetry(level_dbfs=-70), 10)
        self.assertEqual(sent(self.service), [("level_silence", True)])
        self.service.telemetry(telemetry(level_dbfs=-20), 11)
        self.service.telemetry(telemetry(level_dbfs=-20), 13)
        self.assertEqual(sent(self.service), [("level_silence", False)])

    def test_deviation_and_pilot(self):
        for second in (0, 1):
            self.service.telemetry(telemetry(deviation_khz=80, pilot_percent=9), second)
        self.assertEqual(sent(self.service), [("deviation_high", True)])
        for second in (2, 3, 4):
            self.service.telemetry(telemetry(deviation_khz=70, pilot_percent=7), second)
        self.assertEqual(sent(self.service), [("pilot_low", True)])
        for second in (7, 9, 14):
            self.service.telemetry(telemetry(deviation_khz=70, pilot_percent=12), second)
        self.assertEqual(sorted(sent(self.service)), [("deviation_high", False), ("pilot_high", True), ("pilot_low", False)])

    def test_a_node_that_stops_reporting_and_comes_back(self):
        self.service.telemetry(telemetry(level_dbfs=-20), 0)
        self.service.tick(10)
        self.assertEqual(sent(self.service), [])
        self.service.tick(10.5)
        self.assertEqual(sent(self.service), [(LOST_CODE, True)])
        self.service.telemetry(telemetry(level_dbfs=-20), 12)
        self.assertEqual(sent(self.service), [(LOST_CODE, False)])

    def test_active_alarms_are_sent_again(self):
        self.service.tick(0)
        self.service.telemetry(telemetry(temperature=70), 0)
        sent(self.service)
        for second in range(1, 31):
            self.service.telemetry(telemetry(temperature=70), second)
            self.service.tick(second)
        self.assertEqual(sent(self.service), [("temperature_high", True)])

    def test_alarms_of_the_server_are_taken_back_and_cleared(self):
        self.service.seed([{"node_id": "mpx-1", "code": "temperature_high"}, {"node_id": "mpx-1", "code": "unknown"}, None], 0)
        self.assertEqual(self.service.active(), {("mpx-1", "temperature_high")})
        self.service.telemetry(telemetry(temperature=20), 1)
        self.assertEqual(sent(self.service), [("temperature_high", False)])

    def test_what_is_not_a_reading_is_counted_and_ignored(self):
        for message in (None, [], {}, telemetry("Bad Node", level_dbfs=1), telemetry(level_dbfs=float("nan")),
                        telemetry(level_dbfs=True), telemetry(level_dbfs="-3")):
            self.service.telemetry(message, 0)
        self.assertEqual(self.service.rejected, 7)
        self.assertEqual(sent(self.service), [])

    def test_the_chain_gives_level_drift_and_packet_loss(self):
        def status(received, lost):
            return {"nodes": [{"node_id": "ip-mpx", "level_dbfs": -10, "clock_drift_ppm": -60,
                               "rtp": {"received": received, "lost": lost, "reordered": 0}}]}

        for second in range(12):
            self.service.chain(status(100 * second, 5 * second), second)
        self.assertEqual(sorted(sent(self.service)), [("clock_drift_high", True), ("rtp_loss_high", True)])
        self.service.chain({"nodes": [None]}, 13)
        self.service.chain(None, 13)

    def test_report_of_a_recording(self):
        lines = [json.dumps(telemetry(stamp=second * 1000, deviation_khz=80 if second < 5 else 60)) for second in range(12)]
        report = run.report([*lines, "junk", ""], self.service)
        self.assertEqual(report["nodes"]["mpx-1"]["deviation_khz"], {"count": 12, "min": 60.0, "max": 80.0, "mean": 68.3333})
        self.assertEqual(report["alarms"], [{"node_id": "mpx-1", "code": "deviation_high", "raised": 1, "active": False, "active_s": 9.0}])
        self.assertEqual(report["rejected"], 1)

    def test_messages_wait_while_the_server_does_not_answer(self):
        self.service.telemetry(telemetry(temperature=70), 0)
        run.flush(self.service, lambda _: None, lambda _: None)
        self.assertEqual(len(self.service.pending), 1)
        notes = []
        run.flush(self.service, lambda _: False, notes.append)
        self.assertEqual((len(self.service.pending), len(notes)), (0, 1))


class Fake(BaseHTTPRequestHandler):
    received: list = []
    status = 202

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        type(self).received.append((self.headers["authorization"], body))
        self._answer(type(self).status, {"accepted": "x"})

    def do_GET(self):
        self._answer(200, {"active": [{"node_id": "mpx-1", "code": "temperature_high"}], "nodes": []})

    def _answer(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class ServerTest(unittest.TestCase):
    def setUp(self):
        Fake.received, Fake.status = [], 202
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def test_the_answers_of_the_server(self):
        link = ServerLink(self.url, "i" * 32)
        self.assertTrue(link.deliver({"a": 1}))
        self.assertEqual(Fake.received[0][0], "Bearer " + "i" * 32)
        Fake.status = 400
        self.assertIs(link.deliver({"a": 1}), False)
        Fake.status = 503
        self.assertIsNone(link.deliver({"a": 1}))
        self.assertEqual(link.alarms()[0]["code"], "temperature_high")
        self.assertIsNone(ServerLink("http://127.0.0.1:1", None).deliver({}))
        with self.assertRaises(ValueError):
            ServerLink("file:///etc/passwd", None)

    def test_serve_reads_messages_and_delivers_the_alarms(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"NEXUSWAVE_INGEST_TOKEN": "i" * 32}), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(telemetry(temperature=20)) + "\n")), \
                contextlib.redirect_stderr(io.StringIO()):
            events, report = Path(folder, "events.jsonl"), Path(folder, "report.json")
            self.assertEqual(main(["serve", "--server", self.url, "--events", str(events), "--report", str(report)]), 0)
            self.assertIn("temperature_high", events.read_text(encoding="utf-8"))
            self.assertIn("mpx-1", report.read_text(encoding="utf-8"))
        self.assertEqual([(body["payload"]["code"], body["payload"]["active"]) for _, body in Fake.received],
                         [("temperature_high", False)])

    def test_serve_needs_the_token_and_dry_run_prints(self):
        line = json.dumps(telemetry(temperature=70)) + "\n"
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch("sys.stdin", io.StringIO(line)):
                self.assertEqual(main(["serve"]), 2)
            out = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(line)), contextlib.redirect_stdout(out):
                self.assertEqual(main(["serve", "--dry-run"]), 0)
        self.assertEqual(json.loads(out.getvalue())["payload"]["code"], "temperature_high")

    def test_report_command(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "recorded.jsonl")
            path.write_text(json.dumps(telemetry(temperature=70)) + "\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["report", str(path)]), 0)
        self.assertEqual(json.loads(out.getvalue())["alarms"][0]["code"], "temperature_high")


if __name__ == "__main__":
    unittest.main()
