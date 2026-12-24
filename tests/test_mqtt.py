"""NEXUSWAVE-MONITORING - the readings taken over MQTT: settings, checks of every message and the connection.

The broker of these tests is a stand-in on the loopback; the real one is in test_mqtt_broker.py.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import contextlib
import copy
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import mqtt, run  # noqa: E402
from nexuswave_monitoring.service import MonitorService, load_service_config  # noqa: E402

SHIPPED = json.loads((ROOT / "config" / "mqtt.json").read_text(encoding="utf-8"))
ON = {**SHIPPED, "enabled": True, "url": "mqtt://127.0.0.1:1883"}
TOPIC = "nexuswave/mon-1/audio/mpx/status"


def message(**metrics):
    """What NEXUSWAVE-NODE-MONITOR writes."""
    return {"schema_version": "0.0.1", "msg_type": "audio.mpx.status", "msg_id": "mon-1-7", "timestamp_ms": 1000,
            "source": "mon-1", "payload": {"node_id": "mon-1", "metrics": metrics or {"deviation_khz": 80.0}}}


def raw(value):
    return json.dumps(value).encode()


def node(updated_ms, level=-20.0):
    return {"node_id": "mpx-1", "level_dbfs": level, "clock_drift_ppm": 1.5,
            "rtp": {"received": 10, "lost": 0, "reordered": 0}, "peak_limiter": {"enabled": False, "active": False},
            "rds": {"pi": "1234", "ps": "RADIO"}, "updated_ms": updated_ms}


class SettingsTest(unittest.TestCase):
    def test_the_shipped_settings_are_off_and_encrypted(self):
        settings = mqtt.parse_mqtt_config(SHIPPED)
        self.assertFalse(settings.enabled)
        self.assertTrue(settings.tls)

    def test_ports_follow_the_scheme(self):
        self.assertEqual(mqtt.parse_mqtt_config({**ON, "url": "mqtt://localhost"}).port, 1883)
        self.assertEqual(mqtt.parse_mqtt_config({**ON, "url": "mqtts://broker.local"}).port, 8883)

    def test_wrong_settings_are_refused(self):
        wrong = [{"url": "http://127.0.0.1"}, {"url": "mqtt://broker.local"}, {"url": "mqtts://user:x@broker"},
                 {"url": "mqtts://broker:99999"}, {"url": "mqtts://"}, {"enabled": 1}, {"keepalive_s": 1},
                 {"max_message_bytes": 10**6}, {"max_message_bytes": True}, {"client_id": ""},
                 {"password_file": "p"}, {"ca_file": "ca.pem"}, {"unknown": 1}]
        for change in wrong:
            with self.subTest(change), self.assertRaises(ValueError):
                mqtt.parse_mqtt_config({**ON, **change})
        with self.assertRaises(ValueError):
            mqtt.parse_mqtt_config({key: value for key, value in ON.items() if key != "url"})

    def test_plaintext_outside_this_computer_needs_to_be_asked_for(self):
        self.assertFalse(mqtt.parse_mqtt_config({**ON, "url": "mqtt://broker.local", "allow_plaintext": True}).tls)

    def test_the_password_comes_from_the_environment_or_a_file(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NEXUSWAVE_MQTT_PASSWORD", None)
            path = Path(folder) / "secret"
            path.write_text("from-file\n", encoding="utf-8")
            filed = mqtt.parse_mqtt_config({**ON, "username": "monitoring", "password_file": str(path)})
            self.assertEqual(mqtt.password_of(filed), "from-file")
            os.environ["NEXUSWAVE_MQTT_PASSWORD"] = "from-env"
            with self.assertRaises(ValueError):
                mqtt.password_of(filed)
            with self.assertRaises(ValueError):
                mqtt.password_of(mqtt.parse_mqtt_config(ON))  # a password with no account


class MessageTest(unittest.TestCase):
    def test_the_message_of_a_monitor_node_is_a_reading(self):
        self.assertIsNotNone(mqtt.telemetry_from(TOPIC, raw(message()), 16384))

    def test_anything_else_is_refused(self):
        def changed(edit):
            value = copy.deepcopy(message())
            edit(value)
            return raw(value)

        cases = {
            "not JSON": b"{", "not UTF-8": b"\xff", "a list": b"[]", "too deep": b"[" * 9000,
            "NaN": raw(message()).replace(b"80.0", b"NaN"), "huge": raw(message()).replace(b"80.0", b"1e999"),
            "extra key": changed(lambda m: m.update(other=1)),
            "no payload": changed(lambda m: m.pop("payload")),
            "other version": changed(lambda m: m.update(schema_version="9")),
            "other type": changed(lambda m: m.update(msg_type="audio.source.status")),
            "other source": changed(lambda m: m.update(source="mon-2")),
            "other node": changed(lambda m: m["payload"].update(node_id="mon-2")),
            "payload key": changed(lambda m: m["payload"].update(extra=1)),
            "metrics list": changed(lambda m: m["payload"].update(metrics=[1])),
            "metric text": changed(lambda m: m["payload"].update(metrics={"deviation_khz": "80"})),
            "metric bool": changed(lambda m: m["payload"].update(metrics={"deviation_khz": True})),
            "metric name": changed(lambda m: m["payload"].update(metrics={"Bad name": 1})),
            "too many": changed(lambda m: m["payload"].update(metrics={f"m{i}": 1 for i in range(33)})),
            "simulated text": changed(lambda m: m["payload"].update(simulated="yes")),
        }
        for name, payload in cases.items():
            with self.subTest(name):
                self.assertIsNone(mqtt.telemetry_from(TOPIC, payload, 16384))

    def test_size_and_topic(self):
        self.assertIsNone(mqtt.telemetry_from(TOPIC, raw(message()), 50))
        for topic in ("nexuswave/mon-1/node/command", "nexuswave/Mon/audio/mpx/status", "other/mon-1/audio/mpx/status",
                      "nexuswave/mon-1/audio/mpx/status/x"):
            with self.subTest(topic):
                self.assertIsNone(mqtt.telemetry_from(topic, raw(message()), 16384))

    def test_the_chain_status_of_a_node(self):
        topic = "nexuswave/mpx-1/chain"
        self.assertIsNotNone(mqtt.chain_node_from(topic, raw(node(100_000)), 100_500))
        wrong = [node(80_000), node(200_000), node(100_000, level=1.0), {**node(100_000), "extra": 1},
                 {**node(100_000), "node_id": "other"}, {**node(100_000), "rtp": {"received": -1, "lost": 0, "reordered": 0}},
                 {**node(100_000), "rds": {"pi": "zz", "ps": ""}},
                 {**node(100_000), "peak_limiter": {"enabled": False, "active": True}}]
        for value in wrong:
            with self.subTest(value):
                self.assertIsNone(mqtt.chain_node_from(topic, raw(value), 100_500))

    def test_readings_of_the_broker_raise_alarms_and_the_rest_is_counted(self):
        settings = mqtt.parse_mqtt_config(ON)
        service = MonitorService(load_service_config())
        for at in (1000.0, 1002.0):
            run.from_broker(service, settings, TOPIC, raw(message()), False, at)
        self.assertIn(("mon-1", "deviation_high"), service.active())
        run.from_broker(service, settings, TOPIC, raw(message()), True, 1003.0)  # retained: the past
        run.from_broker(service, settings, TOPIC, b"rubbish", False, 1003.0)
        run.from_broker(service, settings, "nexuswave/mpx-1/chain", b"", True, 1003.0)  # only clears
        run.from_broker(service, settings, "nexuswave/mpx-1/chain", raw(node(1_003_000)), True, 1003.0)
        self.assertEqual(service.rejected, 2)
        self.assertIn("mpx-1", service.seen)


class PacketsTest(unittest.TestCase):
    def test_packets_cut_anywhere_and_one_too_long(self):
        stream = mqtt.packet(0x30, b"a" * 200) + mqtt.packet(0x30, b"b" * 5000) + mqtt.packet(0xD0, b"")
        packets = mqtt.Packets(1000)
        found = []
        for index in range(0, len(stream), 7):
            found += packets.feed(stream[index:index + 7])
            self.assertLess(len(packets.data), 1100)
        self.assertEqual(found, [(0x30, b"a" * 200), (0xD0, b"")])
        self.assertEqual(packets.dropped, 1)

    def test_a_malformed_length_ends_the_connection(self):
        with self.assertRaises(ValueError):
            mqtt.Packets(1000).feed(b"\x30\xff\xff\xff\xff\xff")


def read_packet(link, packets, waiting):
    while not waiting:
        chunk = link.recv(4096)
        if not chunk:
            raise OSError("closed")
        waiting += packets.feed(chunk)
    return waiting.pop(0)


class StandInBroker:
    """One connection: accepts it, takes the subscription and publishes what it is given."""

    def __init__(self, publications, code=0):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(20)
        self.port = self.listener.getsockname()[1]
        self.publications = publications
        self.code = code
        self.connect = self.subscribe = b""
        self.done = threading.Event()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        with contextlib.suppress(OSError), self.listener:
            link, _ = self.listener.accept()
            with link:
                link.settimeout(20)
                packets, waiting = mqtt.Packets(1 << 20), []
                self.connect = read_packet(link, packets, waiting)[1]
                link.sendall(mqtt.packet(0x20, bytes([0, self.code])))
                if self.code:
                    return
                self.subscribe = read_packet(link, packets, waiting)[1]
                link.sendall(mqtt.packet(0x90, self.subscribe[:2] + b"\x00"))
                for topic, payload in self.publications:
                    link.sendall(mqtt.packet(0x30, len(topic).to_bytes(2, "big") + topic.encode() + payload))
                self.done.set()
                while True:
                    read_packet(link, packets, waiting)


class ConnectionTest(unittest.TestCase):
    def listen(self, broker, count, password=""):
        settings = mqtt.parse_mqtt_config({**ON, "url": f"mqtt://127.0.0.1:{broker.port}", "username": "monitoring"})
        received, logged = [], []
        subscriber = mqtt.Subscriber(settings, password, mqtt.TELEMETRY_FILTERS,
                                     lambda *what: received.append(what), logged.append)
        thread = threading.Thread(target=subscriber.run, daemon=True)
        thread.start()
        limit = time.monotonic() + 15
        while time.monotonic() < limit and (len(received) < count if count else not logged):
            time.sleep(0.02)
        subscriber.stop.set()
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        return subscriber, received, logged

    def test_it_signs_in_subscribes_and_hands_over(self):
        broker = StandInBroker([(TOPIC, b"x" * 40000), (TOPIC, raw(message()))])
        subscriber, received, _ = self.listen(broker, 1, "made-up-" + "value")
        self.assertEqual(received, [(TOPIC, raw(message()), False)])
        self.assertEqual(subscriber.dropped, 1)
        self.assertIn(b"monitoring", broker.connect)
        self.assertIn(b"made-up-value", broker.connect)
        for name in mqtt.TELEMETRY_FILTERS:
            self.assertIn(name.encode(), broker.subscribe)

    def test_a_refused_account_is_said_without_the_password(self):
        broker = StandInBroker([], code=5)
        _, received, logged = self.listen(broker, 0, "made-up-" + "value")
        self.assertEqual(received, [])
        self.assertIn("code 5", logged[0])
        self.assertNotIn("made-up-value", " ".join(logged))

    def test_serve_reads_from_the_broker_when_the_file_turns_it_on(self):
        broker = StandInBroker([(TOPIC, raw(message()))])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mqtt.json"
            path.write_text(json.dumps({**ON, "url": f"mqtt://127.0.0.1:{broker.port}"}), encoding="utf-8")
            report = Path(folder) / "report.json"
            taken = threading.Event()
            real = run.from_broker

            def noting(*args):
                real(*args)
                taken.set()

            def until_taken():  # the run ends once the reading has been taken
                if taken.is_set():
                    raise KeyboardInterrupt
                return set()

            service = MonitorService(load_service_config())
            service.tick = lambda now: until_taken()  # type: ignore[method-assign]
            args = mock.Mock(dry_run=True, server="http://127.0.0.1:9", events=None, chain=False, report=report)
            settings, password = run.broker_of(path)
            with mock.patch.object(run, "from_broker", noting), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(run.serve(args, service, [], settings, password), 0)
            self.assertIn("mon-1", json.loads(report.read_text(encoding="utf-8"))["nodes"])

    def test_off_by_default_and_wrong_settings_stop_the_start(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NEXUSWAVE_MQTT_CONFIG", None)
            self.assertEqual(run.broker_of(None), (None, ""))
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()) as said:
            path = Path(folder) / "mqtt.json"
            path.write_text("{}", encoding="utf-8")
            self.assertEqual(run.main(["serve", "--dry-run", "--mqtt-config", str(path)]), 2)
        self.assertIn("MQTT settings", said.getvalue())


if __name__ == "__main__":
    unittest.main()
