"""NEXUSWAVE-MONITORING - signing in with the accounts of the server, against a stand-in of the server on the loopback.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import contextlib
import io
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import accounts, server_readings, web
from nexuswave_monitoring.history import HistoryConfig
from nexuswave_monitoring.service import CONFIG_FILE
from nexuswave_monitoring.station import Station

BASE = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
READ, ADMIN = "read-token-000000000", "admin-token-00000000"
PASSWORD, SECOND = "a long password", "123456"
KEYS = {web.READ_TOKEN_VARIABLE: READ, web.ADMIN_TOKEN_VARIABLE: ADMIN}


class FakeServer:
    """The routes of NEXUSWAVE-SERVER this service uses, as its contract describes them."""

    def __init__(self):
        self.users = {"ana": "admin", "tom": "technician", "olga": "operator", "eve": "observer", "two": "admin"}
        self.tokens = {}
        self.asked = []
        self.power_offered = True
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def answer(self, status, value):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                if self.path == "/api/v1/logout":
                    fake.tokens.pop(self.headers.get("authorization", "")[7:], None)
                    return self.answer(200, {})
                name = body.get("name")
                if name not in fake.users or body.get("password") != PASSWORD:
                    return self.answer(401, {"error": "unauthorized"})
                if name == "two":
                    if "code" not in body:
                        return self.answer(401, {"error": "code_required"})
                    if body["code"] != SECOND:
                        return self.answer(401, {"error": "unauthorized"})
                token = f"server-{name}-{len(fake.asked)}-{len(fake.tokens)}"
                fake.tokens[token] = name
                return self.answer(200, {"token": token, "name": name, "role": fake.users[name], "totp": name == "two"})

            def do_GET(self):
                path = self.path.partition("?")[0]
                if path == "/healthz":
                    return self.answer(200, {"status": "ok"})
                name = fake.tokens.get(self.headers.get("authorization", "")[7:])
                if name is None or name not in fake.users:
                    return self.answer(401, {"error": "unauthorized"})
                role = fake.users[name]
                fake.asked.append((name, path))
                if path == "/api/v1/me":
                    return self.answer(200, {"name": name, "role": role, "totp": False, "recovery_codes_left": 0})
                if path == "/api/v1/nodes":
                    return self.answer(200, {"nodes": [{"node_id": "tx-1", "online": True, "last_seen_ms": 1,
                                                        "last_message": "x"}]})
                if path == "/api/v1/emission":
                    entry = {"sequence": 1, "start_ms": 1000, "source": "a", "source_name": "Link", "profile": "p",
                             "profile_name": "Day", "interrupted": False, "simulated": True}
                    return self.answer(200, {"available": True, "simulated": True, "entries": [
                        {**entry, "reason": "schedule"}, {**entry, "reason": "silence", "end_ms": 2000}, "junk"]})
                if path == "/api/v1/nodes/tx-1/power-schedule" and fake.power_offered:
                    return self.answer(200, {"programme": {"enabled": True, "max_w": 100}, "level_w": 40, "reason": "slot",
                                             "next": None, "clock_ok": True, "simulated": True, "changes": []})
                if path == "/api/v1/nodes/tx-1/rds-live":
                    if role == "observer":
                        return self.answer(403, {"error": "forbidden"})
                    return self.answer(200, {"programme": {"enabled": True}, "ps": ["NEXUS"], "radiotext": "Hello",
                                             "slot": None, "sent_ms": 5, "clock_ok": True})
                return self.answer(404, {"error": "not_found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.up = True

    def stop(self):
        if self.up:
            self.up = False
            self.server.shutdown()
            self.server.server_close()


class Base(unittest.TestCase):
    def serve(self, keys=KEYS, **settings):
        self.fake = FakeServer()
        self.addCleanup(self.fake.stop)
        self.station = Station(BASE, HistoryConfig(), simulated=True)
        page = web.start(web.WebSettings(True, "127.0.0.1", 0, **settings), self.station, keys, self.fake.url)
        self.addCleanup(self.station.close)
        self.addCleanup(page.server_close)
        self.addCleanup(page.shutdown)
        self.page, self.url = page, f"http://127.0.0.1:{page.server_address[1]}"
        self.moment = 1000.0
        if page.accounts is not None:
            page.accounts.clock = lambda: self.moment

    def call(self, path, token=None, method="GET", body=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=body, headers=headers, method=method)
        with contextlib.redirect_stderr(io.StringIO()) as log:
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    status, answer = response.status, json.loads(response.read())
            except urllib.error.HTTPError as error:
                with error:
                    status, answer = error.code, json.loads(error.read())
        self.log = log.getvalue()
        return status, answer

    def sign_in(self, name, **more):
        status, answer = self.call("/api/signin", method="POST", body={"name": name, "password": PASSWORD, **more})
        self.assertEqual(status, 200, answer)
        return answer["token"]

    def fails(self, expected, *arguments, **keywords):
        status, answer = self.call(*arguments, **keywords)
        self.assertEqual((status, answer.get("error")), expected)


class SignInTest(Base):
    def test_reading_needs_an_account_and_a_key_is_refused_while_the_server_answers(self):
        self.serve()
        self.fails((401, "sign_in_needed"), "/api/status")
        self.fails((401, "keys_not_accepted"), "/api/status", READ)
        self.fails((401, "keys_not_accepted"), "/api/settings", ADMIN, "PUT", {"retention_hours": 48})
        token = self.sign_in("eve")
        self.assertEqual(self.call("/api/status", token)[1]["may"], {"settings": False, "silences": False})
        self.assertFalse(token.startswith("server-"))
        about = self.call("/api/session", token)[1]
        self.assertEqual(about["signed_in"], {"name": "eve", "role": "observer", "read_only": False})
        self.assertFalse(about["keys_accepted"])

    def test_the_second_factor_is_not_skipped_and_nothing_secret_is_logged(self):
        self.serve()
        self.fails((401, "code_required"), "/api/signin", method="POST", body={"name": "two", "password": PASSWORD})
        self.fails((401, "wrong_account"), "/api/signin", method="POST",
                   body={"name": "two", "password": PASSWORD, "code": "000000"})
        self.sign_in("two", code=SECOND)
        self.assertNotIn(PASSWORD, self.log)
        self.assertNotIn(SECOND, self.log)
        self.assertNotIn("server-two", self.log)

    def test_the_roles_of_the_server_say_who_changes_what(self):
        self.serve()
        silence = {"minutes": 5}
        limits = {"limits": {"temperature_high": {"value": 80}}}
        for name, settings, silences in (("ana", 200, 201), ("tom", 200, 201), ("olga", 403, 201), ("eve", 403, 403)):
            token = self.sign_in(name)
            self.assertEqual(self.call("/api/settings", token, "PUT", limits)[0], settings, name)
            self.assertEqual(self.call("/api/silences", token, "POST", silence)[0], silences, name)
        self.fails((401, "sign_in_needed"), "/api/silences", method="POST", body=silence)

    def test_wrong_passwords_block_the_address(self):
        self.serve()
        for _ in range(web.WRONG_LIMIT):
            self.fails((401, "wrong_account"), "/api/signin", method="POST", body={"name": "ana", "password": "no"})
        self.fails((429, "too_many_attempts"), "/api/signin", method="POST", body={"name": "ana", "password": PASSWORD})

    def test_a_change_of_the_account_takes_effect_at_once_for_changes_and_soon_for_reading(self):
        self.serve()
        token = self.sign_in("ana")
        self.fake.users["ana"] = "observer"
        self.fails((403, "role_not_allowed"), "/api/silences", token, "POST", {"minutes": 5})
        del self.fake.users["ana"]
        self.moment += accounts.CHECK_S
        self.fails((401, "wrong_token"), "/api/status", token)

    def test_signing_out_ends_both_sessions_and_an_idle_one_ends_by_itself(self):
        self.serve()
        token = self.sign_in("ana")
        self.assertEqual(self.call("/api/signout", token, "POST", {})[0], 200)
        self.assertEqual(self.fake.tokens, {})
        self.fails((401, "wrong_token"), "/api/status", token)
        token = self.sign_in("ana")
        self.moment += accounts.IDLE_S + 1
        self.fails((401, "wrong_token"), "/api/status", token)

    def test_with_the_server_down_the_keys_work_and_a_session_only_reads_for_a_while(self):
        self.serve()
        token = self.sign_in("ana")
        self.fake.stop()
        self.moment += accounts.CHECK_S
        self.assertEqual(self.call("/api/status", token)[1]["may"], {"settings": False, "silences": False})
        self.fails((503, "server_unreachable"), "/api/silences", token, "POST", {"minutes": 5})
        self.assertEqual(self.call("/api/status", READ)[0], 200)
        self.assertEqual(self.call("/api/silences", ADMIN, "POST", {"minutes": 5})[0], 201)
        self.fails((503, "server_unreachable"), "/api/signin", method="POST", body={"name": "ana", "password": PASSWORD})
        self.moment += 301
        self.fails((401, "wrong_token"), "/api/status", token)

    def test_no_grace_ends_the_session_when_the_server_stops_answering(self):
        self.serve(session_grace_minutes=0)
        token = self.sign_in("ana")
        self.fake.stop()
        self.moment += accounts.CHECK_S
        self.fails((401, "wrong_token"), "/api/status", token)

    def test_the_other_ways_to_sign_in(self):
        self.serve(sign_in="server_only")
        self.fake.stop()
        self.fails((401, "keys_not_accepted"), "/api/status", ADMIN)
        self.serve(sign_in="server_and_keys")
        self.assertEqual(self.call("/api/status", ADMIN)[0], 200)
        self.sign_in("ana")
        self.serve(sign_in="keys")
        self.assertEqual(self.call("/api/status", READ)[0], 200)
        self.fails((404, "not_found"), "/api/signin", method="POST", body={"name": "ana", "password": PASSWORD})

    def test_the_server_address_and_the_settings_are_checked(self):
        with self.assertRaisesRegex(ValueError, "https"):
            accounts.ServerApi("http://192.0.2.1:18190")
        accounts.ServerApi("http://192.0.2.1:18190", allow_plaintext=True)
        for wrong in ("ftp://x", "https://user:secret@x", "x"):
            with self.assertRaises(ValueError):
                accounts.ServerApi(wrong)
        good = json.loads(web.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertEqual((good["sign_in"], good["enabled"]), ("server", False))
        old = {key: good[key] for key in web.REQUIRED_KEYS}
        self.assertEqual(web.parse_web_config(old).sign_in, "server")
        for change in ({"sign_in": "none"}, {"session_grace_minutes": 61}, {"session_grace_minutes": True},
                       {"readings": ["x"]}, {"readings": "rds"}, {"server": 1}, {"server_allow_plaintext": "no"}):
            with self.assertRaises(ValueError, msg=str(change)):
                web.parse_web_config({**good, **change})


class ServerReadingsTest(Base):
    def test_a_person_sees_what_the_role_allows(self):
        self.serve()
        data = self.call("/api/server", self.sign_in("tom"))[1]
        self.assertEqual((data["node"], data["power"]["level_w"], data["rds"]["ps"]), ("tx-1", 40, ["NEXUS"]))
        self.assertEqual([entry["reason"] for entry in data["broadcast_log"]["entries"]], ["schedule", "silence"])
        self.assertEqual([entry["reason"] for entry in data["silence"]["entries"]], ["silence"])
        self.fake.power_offered = False
        data = self.call("/api/server?node=../x", self.sign_in("eve"))[1]
        self.assertEqual((data["rds"], data["power"]), ({"error": "role_not_allowed"}, {"error": "not_offered"}))

    def test_only_the_parts_switched_on_are_asked_for(self):
        self.serve(readings=("silence",))
        data = self.call("/api/server", self.sign_in("ana"))[1]
        self.assertEqual(sorted(key for key in data if key in server_readings.READINGS), ["silence"])
        self.assertNotIn(("ana", "/api/v1/nodes"), self.fake.asked)

    def test_a_key_sees_none_of_it(self):
        self.serve(sign_in="server_and_keys")
        data = self.call("/api/server", ADMIN)[1]
        self.assertEqual((data["available"], data["reason"]), (False, "needs_account"))
        self.assertEqual(self.fake.asked, [])

    def test_the_demo_marks_everything_as_simulated(self):
        data = server_readings.demo(server_readings.READINGS, 1_800_000_000.0)
        self.assertTrue(all(data[name]["simulated"] for name in server_readings.READINGS))
        station = Station(BASE, HistoryConfig(), simulated=True)
        page = web.start(web.WebSettings(True, "127.0.0.1", 0), station, {}, demo=True)
        self.addCleanup(station.close)
        self.addCleanup(page.server_close)
        self.addCleanup(page.shutdown)
        self.url = f"http://127.0.0.1:{page.server_address[1]}"
        self.assertTrue(self.call("/api/session")[1]["open"])
        self.assertTrue(self.call("/api/server")[1]["power"]["simulated"])


if __name__ == "__main__":
    unittest.main()
