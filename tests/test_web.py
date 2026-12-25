"""NEXUSWAVE-MONITORING - the web page and its HTTP interface, on the loopback.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import contextlib
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import run, web
from nexuswave_monitoring.history import HistoryConfig
from nexuswave_monitoring.service import CONFIG_FILE, LOST_CODE
from nexuswave_monitoring.station import Station

BASE = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
READ, ADMIN = "read-token-000000000", "admin-token-00000000"
NOW = 1_800_000_000.0
STATIC = ROOT / "src" / "nexuswave_monitoring" / "web"


class SettingsOfThePageTest(unittest.TestCase):
    def test_as_shipped_the_page_is_off_and_on_this_computer_only(self):
        settings = web.load_web_config()
        self.assertFalse(settings.enabled)
        self.assertTrue(settings.local)
        self.assertEqual(web.tokens_of(settings, {}), ("", ""))

    def test_outside_this_computer_a_token_and_https_are_needed(self):
        outside = web.WebSettings(True, "0.0.0.0", sign_in="keys")
        with self.assertRaisesRegex(ValueError, "READ_TOKEN"):
            web.tokens_of(outside, {})
        with self.assertRaisesRegex(ValueError, "cert_file"):
            web.tokens_of(outside, {web.READ_TOKEN_VARIABLE: READ})
        web.tokens_of(web.WebSettings(True, "0.0.0.0", allow_plaintext=True, sign_in="keys"), {web.READ_TOKEN_VARIABLE: READ})
        for environment in ({web.ADMIN_TOKEN_VARIABLE: "short"}, {web.READ_TOKEN_VARIABLE: READ, web.ADMIN_TOKEN_VARIABLE: READ}):
            with self.assertRaises(ValueError):
                web.tokens_of(web.WebSettings(), environment)

    def test_wrong_settings_are_refused(self):
        good = json.loads(web.CONFIG_FILE.read_text(encoding="utf-8"))
        for change in ({"port": 70000}, {"port": True}, {"enabled": 1}, {"host": ""}, {"cert_file": "a"}, {"other": 1}):
            with self.assertRaises(ValueError, msg=str(change)):
                web.parse_web_config({**good, **change})


class PageTest(unittest.TestCase):
    def serve(self, read=READ, admin=ADMIN):
        station = Station(BASE, HistoryConfig(), simulated=True)
        environment = {key: value for key, value in ((web.READ_TOKEN_VARIABLE, read), (web.ADMIN_TOKEN_VARIABLE, admin)) if value}
        server = web.start(web.WebSettings(True, "127.0.0.1", 0, sign_in="keys"), station, environment)
        server.clock = lambda: NOW
        self.addCleanup(station.close)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        station.service.telemetry(
            {"payload": {"node_id": "mpx-1", "metrics": {"temperature": 70, "level_dbfs": -10}}}, NOW - 5)
        station.keep(station.service.events, NOW - 5)
        station.service.events.clear()
        return station

    def call(self, path, token=None, method="GET", body=None, headers=None):
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read(), response.headers
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read(), error.headers

    def get(self, path, token=READ):
        status, body, _ = self.call(path, token)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def test_the_page_and_its_security_headers(self):
        self.serve()
        for path in web.STATIC:
            status, body, headers = self.call(path)
            self.assertEqual(status, 200, path)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertTrue(body)
        self.assertEqual(self.call("/../service.py")[0], 404)
        self.assertEqual(self.call("/", headers={"Host": "evil.example"})[0], 421)

    def test_reading_needs_the_token_when_there_is_one(self):
        self.serve()
        self.assertEqual(self.call("/api/status")[0], 401)
        self.assertEqual(self.call("/api/status", "wrong-token-000000000")[0], 401)
        status = self.get("/api/status")
        self.assertTrue(status["simulated"])
        self.assertEqual(status["active"][0]["code"], "temperature_high")
        self.assertEqual(status["nodes"][0]["metrics"]["temperature"], 70)
        self.get("/api/status", ADMIN)

    def test_without_a_read_token_the_loopback_reads_and_without_an_administrator_nothing_changes(self):
        self.serve(read="", admin="")
        self.get("/api/status", None)
        status, body, _ = self.call("/api/silences", method="POST", body={"minutes": 5})
        self.assertEqual((status, json.loads(body)["error"]), (403, "changes_closed"))

    def test_data_of_charts_log_and_reports(self):
        self.serve()
        self.assertIn({"node_id": "mpx-1", "metric": "temperature"}, self.get("/api/series")["series"])
        chart = self.get("/api/history?node=mpx-1&metric=temperature&hours=1")
        self.assertEqual((chart["points"][0]["max"], chart["points"][0]["simulated"]), (70, True))
        self.assertEqual(chart["limits"][0]["code"], "temperature_high")
        self.assertEqual(self.get("/api/alarms/log")["log"][0]["code"], "temperature_high")
        day = "2027-01-15"
        self.assertEqual(len(self.get(f"/api/report?period=day&date={day}")["readings"]), 2)
        status, body, headers = self.call(f"/api/report?period=month&date={day[:7]}&format=csv", READ)
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertTrue(body.startswith(b"type,period,node_id"))
        for path in ("/api/report?date=x", "/api/history?hours=0", "/api/history?hours=x"):
            self.assertEqual(self.call(path, READ)[0], 400, path)

    def test_only_the_administrator_changes_things(self):
        station = self.serve()
        body = {"limits": {"temperature_high": {"value": 80}}}
        self.assertEqual(self.call("/api/settings", READ, "PUT", body)[0], 403)
        self.assertEqual(self.call("/api/settings", None, "PUT", body)[0], 401)
        self.assertEqual(self.call("/api/settings", ADMIN, "PUT", body, {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.call("/api/settings", ADMIN, "PUT", b"{" * 20000)[0], 413)
        self.assertEqual(self.call("/api/settings", ADMIN, "PUT", b"{")[0], 400)
        self.assertEqual(self.call("/api/settings", ADMIN, "PUT", {"retention_hours": 2})[0], 400)
        with contextlib.redirect_stderr(io.StringIO()) as audit:
            self.assertEqual(self.call("/api/settings", ADMIN, "PUT", body)[0], 200)
            status, answer, _ = self.call("/api/silences", ADMIN, "POST", {"minutes": 5, "code": LOST_CODE})
            self.assertEqual(status, 201)
            identifier = json.loads(answer)["id"]
            self.assertEqual(self.call(f"/api/silences/{identifier}", ADMIN, "DELETE")[0], 200)
            self.assertEqual(self.call(f"/api/silences/{identifier}", ADMIN, "DELETE")[0], 404)
        self.assertIn("changed the settings", audit.getvalue())
        self.assertEqual(station.settings.table()[7]["value"], 80)

    def test_wrong_tokens_are_limited(self):
        self.serve()
        for _ in range(web.WRONG_LIMIT):
            self.assertEqual(self.call("/api/status", "wrong-token-000000000")[0], 401)
        self.assertEqual(self.call("/api/status", READ)[0], 429)


@unittest.skipUnless(shutil.which("openssl"), "openssl makes the certificate")
class HttpsTest(unittest.TestCase):
    def test_the_page_over_https_and_a_plain_request_that_gets_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            cert, key = str(Path(folder) / "cert.pem"), str(Path(folder) / "key.pem")
            made = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                                   "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", key, "-out", cert],
                                  capture_output=True, timeout=60)
            if made.returncode:
                self.skipTest("openssl could not make a certificate")
            station = Station(BASE, HistoryConfig())
            server = web.start(web.WebSettings(True, "127.0.0.1", 0, cert, key, sign_in="keys"), station, {})
            try:
                port = server.server_address[1]
                context = ssl.create_default_context(cafile=cert)
                with urllib.request.urlopen(f"https://localhost:{port}/", context=context, timeout=10) as response:
                    self.assertEqual(response.status, 200)
                with self.assertRaises(OSError):
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10)
            finally:
                server.shutdown()
                server.server_close()
                station.close()


class LanguagesTest(unittest.TestCase):
    def test_eight_languages_with_the_same_texts(self):
        texts = json.loads((STATIC / "i18n.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(texts), ["de", "en", "es", "fr", "it", "ja", "pt", "zh"])
        for language, entries in texts.items():
            with self.subTest(language):
                self.assertEqual(set(entries), set(texts["en"]))
                self.assertTrue(all(entries.values()))

    def test_every_text_the_page_asks_for_exists(self):
        texts = json.loads((STATIC / "i18n.json").read_text(encoding="utf-8"))["en"]
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        script = (STATIC / "app.js").read_text(encoding="utf-8")
        wanted = set(re.findall(r'data-t="([^"]+)"', page)) | set(re.findall(r'\bt\("([^"]+)"\)', script))
        wanted |= {f"c.{limit['code']}" for limit in BASE["limits"]} | {f"m.{limit['metric']}" for limit in BASE["limits"]}
        wanted |= {f"c.{LOST_CODE}", "severity.info", "severity.warning", "severity.critical"}
        wanted |= {f"role.{role}" for role in ("admin", "technician", "operator", "observer", "administrator", "reader")}
        wanted |= {f"why.{why}" for why in ("default", "schedule", "silence", "manual", "override", "slot")}
        wanted |= {f"station.{name}" for name in ("broadcast_log", "silence", "power", "rds", "needs_account",
                                                   "server_unreachable")}
        wanted |= {f"part.{name}" for name in ("not_allowed", "role_not_allowed", "not_offered", "too_many_attempts", "other")}
        wanted |= {f"err.{name}" for name in ("sign_in_needed", "keys_not_accepted", "wrong_account", "code_required",
                                               "server_unreachable", "server_no_accounts", "server_refused",
                                               "role_not_allowed")}
        refused = re.findall(r'Refused\([^,]+(?: if \w+ else \d+)?, "(\w+)"\)', Path(web.__file__).read_text(encoding="utf-8"))
        wanted |= {f"err.{name}" for name in ("wrong_token", "token_needed", "administrator_needed", "changes_closed",
                                               "too_many_attempts", "rejected", "other")}
        self.assertIn("wrong_token", refused)
        self.assertEqual(sorted(wanted - set(texts)), [])

    def test_every_secret_field_has_an_eye(self):
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        script = (STATIC / "app.js").read_text(encoding="utf-8")
        hidden = re.findall(r'<input[^>]*type="password"[^>]*>', page)
        self.assertGreaterEqual(len(hidden), 2)
        for field in hidden:
            name = re.search(r'id="(\w+)"', field).group(1)
            self.assertIn(f'{field}<button type="button" class="eye" data-eye="{name}"', page)
        self.assertIsNone(re.search(r'type:\s*"password"', script), "a field made by the script needs its eye too")

    def test_the_page_never_writes_markup_from_data(self):
        script = (STATIC / "app.js").read_text(encoding="utf-8")
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(banned, script)


class ServiceWithThePageTest(unittest.TestCase):
    def test_serve_keeps_history_next_to_the_events_and_ends_with_its_input(self):
        with tempfile.TemporaryDirectory() as folder:
            line = json.dumps({"payload": {"node_id": "mpx-1", "metrics": {"temperature": 70}}}) + "\n"
            done = subprocess.run(
                [sys.executable, "-m", "nexuswave_monitoring", "serve", "--dry-run", "--events", str(Path(folder) / "e.jsonl")],
                input=line, capture_output=True, text=True, timeout=60, cwd=folder,
                env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue((Path(folder) / "history.sqlite").is_file())

    def test_demo_keeps_nothing_and_refuses_real_inputs(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            run.main(["serve", "--demo", "--chain"])
        args = mock.Mock(web_config=None, web=False, data=None, events=None, demo=True, config=CONFIG_FILE,
                         history_config=ROOT / "config" / "history.json", simulated=True)
        with contextlib.redirect_stderr(io.StringIO()):
            station, page = run.station_of(args)
        self.assertIsNone(page)
        self.assertEqual(list(station.service.pending), [])
        self.assertTrue(station.status(__import__("time").time())["simulated"])
        self.assertTrue(station.history.log())
        station.close()


if __name__ == "__main__":
    unittest.main()
