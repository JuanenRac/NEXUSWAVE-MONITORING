"""NEXUSWAVE-MONITORING - cut answers of the server, values too large for a float and input that cannot be read.

The only network is a stand-in on loopback.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import argparse
import contextlib
import io
import json
import socket
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import run
from nexuswave_monitoring.link import ServerLink
from nexuswave_monitoring.service import CONFIG_FILE, MonitorService, load_service_config, parse_service_config

HUGE = 10**400


class OneAnswer:
    """A loopback server that reads one request, writes the given bytes and cuts the connection."""

    def __init__(self, answer: bytes) -> None:
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.answer = answer
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        client, _ = self.listener.accept()
        with client:
            request = b""
            while b"\r\n\r\n" not in request:
                request += client.recv(4096)
            head, _, body = request.partition(b"\r\n\r\n")
            length = next((int(line.split(b":")[1]) for line in head.lower().split(b"\r\n")
                           if line.startswith(b"content-length:")), 0)
            while len(body) < length:
                body += client.recv(4096)
            client.sendall(self.answer)

    def close(self) -> None:
        self.thread.join(5)
        self.listener.close()


CUT_BODY = b"HTTP/1.1 200 OK\r\ncontent-length: 100\r\n\r\n{\"active\""
NOT_HTTP = b"this is not an HTTP answer\r\n\r\n"


class CutAnswerTest(unittest.TestCase):
    def call(self, answer: bytes, action):
        server = OneAnswer(answer)
        self.addCleanup(server.close)
        return action(ServerLink(server.url, "token"))

    def test_an_answer_cut_or_not_http_is_an_unreachable_server(self):
        for answer in (CUT_BODY, NOT_HTTP):
            self.assertEqual(self.call(answer, ServerLink.alarms), [], answer)
            self.assertIsNone(self.call(answer, ServerLink.chain), answer)
            self.assertIsNone(self.call(answer, lambda link: link.deliver({"payload": {}})), answer)


class HugeNumberTest(unittest.TestCase):
    def setUp(self):
        self.service = MonitorService(load_service_config(CONFIG_FILE))

    def test_a_reading_too_large_for_a_float_is_refused(self):
        self.service.reading("mpx-1", "level_dbfs", HUGE, 0.0)
        self.service.reading("mpx-1", "level_dbfs", -HUGE, 0.0)
        self.assertEqual((self.service.rejected, self.service.seen), (2, {}))

    def test_packet_counters_too_large_for_a_float_are_left_out(self):
        self.service.chain({"nodes": [{"node_id": "mpx-1", "rtp": {"received": HUGE, "lost": 0}}]}, 0.0)
        self.assertEqual(self.service.counters, {})

    def test_a_replay_refuses_a_timestamp_too_large_and_goes_on(self):
        lines = [json.dumps({"timestamp_ms": HUGE, "payload": {}}),
                 json.dumps({"timestamp_ms": 1000, "payload": {"node_id": "mpx-1", "metrics": {"level_dbfs": -10}}})]
        report = run.report(lines, self.service)
        self.assertEqual(report["rejected"], 1)
        self.assertEqual((report["from_s"], report["to_s"]), (1.0, 1.0))

    def test_a_setting_too_large_or_a_limit_that_is_not_an_object_is_refused(self):
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        for change in ({"resend_after_s": HUGE}, {"limits": [7]}, {"limits": 7}, {"limits": [None]}):
            with self.assertRaises(ValueError, msg=str(change)[:40]):
                parse_service_config({**config, **change})


class InputThatCannotBeReadTest(unittest.TestCase):
    def test_serve_ends_when_reading_the_input_fails(self):
        def lines():
            yield "\n"
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

        args = argparse.Namespace(dry_run=True, server="http://127.0.0.1:9", events=None, chain=False, report=None)
        result: list[int] = []
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            worker = threading.Thread(
                target=lambda: result.append(run.serve(args, MonitorService(load_service_config()), lines())), daemon=True)
            worker.start()
            worker.join(10)
        self.assertFalse(worker.is_alive(), "serve did not end")
        self.assertEqual(result, [1])
        self.assertIn("cannot be read", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
