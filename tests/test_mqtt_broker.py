"""NEXUSWAVE-MONITORING - the MQTT input against a real broker with TLS, accounts and an access list.

Needs mosquitto, mosquitto_passwd and openssl; skipped without them, unless NEXUSWAVE_REQUIRE_BROKER is 1. The
readings are made up.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import mqtt  # noqa: E402


def tool(name):
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/usr/local/sbin")


TOOLS = {name: tool(name) for name in ("mosquitto", "mosquitto_passwd", "mosquitto_pub", "openssl")}
REQUIRED = os.environ.get("NEXUSWAVE_REQUIRE_BROKER") == "1"


@unittest.skipUnless(all(TOOLS.values()) or REQUIRED, "no mosquitto or openssl here")
class RealBrokerTest(unittest.TestCase):
    def test_readings_arrive_over_tls_and_only_what_the_account_may_read(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            os.chmod(folder, 0o755)

            def openssl(*args):
                subprocess.run([TOOLS["openssl"], *args], cwd=folder, check=True, capture_output=True)

            openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=test authority",
                    "-keyout", "ca.key", "-out", "ca.crt")
            openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", "server.key",
                    "-out", "server.csr")
            (folder / "ext").write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\n", encoding="ascii")
            openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial",
                    "-days", "1", "-extfile", "ext", "-out", "server.crt")
            words = {name: secrets.token_hex(12) for name in ("monitoring", "mon-1")}
            for index, (name, word) in enumerate(words.items()):
                flags = ["-c", "-b"] if index == 0 else ["-b"]  # mosquitto_passwd takes its options one by one
                subprocess.run([TOOLS["mosquitto_passwd"], *flags, "users", name, word], cwd=folder, check=True,
                               capture_output=True)
            (folder / "acl").write_text(
                "user monitoring\ntopic read nexuswave/+/audio/+/status\ntopic read nexuswave/+/chain\n"
                "pattern write nexuswave/%u/#\n", encoding="ascii")
            for name in ("users", "acl", "server.key"):
                os.chmod(folder / name, 0o644)  # a test's own files: the broker may run under another account
            with socket.create_server(("127.0.0.1", 0)) as probe:
                port = probe.getsockname()[1]
            (folder / "broker.conf").write_text(
                f"listener {port} 127.0.0.1\ncafile {folder}/ca.crt\ncertfile {folder}/server.crt\n"
                f"keyfile {folder}/server.key\nallow_anonymous false\npassword_file {folder}/users\n"
                f"acl_file {folder}/acl\nuser {os.environ.get('USER', 'root')}\n", encoding="ascii")
            broker = subprocess.Popen([TOOLS["mosquitto"], "-c", str(folder / "broker.conf")])
            try:
                settings = mqtt.parse_mqtt_config({
                    "enabled": True, "url": f"mqtts://localhost:{port}", "username": "monitoring", "password_file": "",
                    "ca_file": str(folder / "ca.crt"), "allow_plaintext": False, "client_id": "monitoring-test",
                    "keepalive_s": 5, "max_message_bytes": 1024})
                received, logged = [], []
                subscriber = mqtt.Subscriber(settings, words["monitoring"], mqtt.TELEMETRY_FILTERS,
                                             lambda *what: received.append(what), logged.append)
                thread = threading.Thread(target=subscriber.run, daemon=True)
                thread.start()
                self.assertTrue(subscriber.subscribed.wait(20), logged)

                def publish(topic, text):
                    subprocess.run([TOOLS["mosquitto_pub"], "-h", "localhost", "-p", str(port), "--cafile",
                                    str(folder / "ca.crt"), "-u", "mon-1", "-P", words["mon-1"], "-q", "1",
                                    "-t", topic, "-m", text], check=True, capture_output=True, timeout=20)

                topic = "nexuswave/mon-1/audio/mpx/status"
                reading = json.dumps({"schema_version": "0.0.1", "msg_type": "audio.mpx.status", "msg_id": "mon-1-1",
                                      "timestamp_ms": 1, "source": "mon-1",
                                      "payload": {"node_id": "mon-1", "metrics": {"deviation_khz": 80}}})
                publish("nexuswave/mon-2/audio/mpx/status", reading)  # not its own: the broker drops it
                publish(topic, "x" * 5000)  # longer than the limit: thrown away here
                publish(topic, reading)
                limit = time.monotonic() + 20
                while not received and time.monotonic() < limit:
                    time.sleep(0.05)
                time.sleep(6)  # longer than the keep alive: the pings keep the connection
                publish(topic, reading)
                limit = time.monotonic() + 20
                while len(received) < 2 and time.monotonic() < limit:
                    time.sleep(0.05)
                subscriber.stop.set()
                thread.join(timeout=10)
                self.assertEqual([what[0] for what in received], [topic, topic], logged)
                self.assertEqual(subscriber.dropped, 1)
                self.assertEqual(logged, [])
                self.assertIsNotNone(mqtt.telemetry_from(topic, received[0][1], settings.max_message_bytes))
            finally:
                broker.terminate()
                broker.wait(timeout=20)


if __name__ == "__main__":
    unittest.main()
