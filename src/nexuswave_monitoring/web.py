"""NEXUSWAVE-MONITORING - the web page of the service and its HTTP interface. Off as shipped.

Listens on the loopback unless told otherwise. On another address it needs HTTPS (or an explicit choice).

People sign in with their account of NEXUSWAVE-SERVER (`accounts.py`), and its roles say who may change what. The keys of
this service (from the environment) are used when the server does not answer, or as `sign_in` says.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import socket
import socketserver
import sqlite3
import ssl
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from nexuswave_monitoring import __version__, export, metrics, server_readings
from nexuswave_monitoring.accounts import (
    SETTINGS_ROLES,
    SILENCE_ROLES,
    Accounts,
    ServerApi,
    Session,
    SignInRefused,
    is_loopback,
)
from nexuswave_monitoring.history import MAX_LOG
from nexuswave_monitoring.service import SEVERITIES
from nexuswave_monitoring.station import Station

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "web.json"
STATIC_FOLDER = Path(__file__).resolve().parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/i18n.json": ("i18n.json", "application/json; charset=utf-8"),
}
REQUIRED_KEYS = {"enabled", "host", "port", "cert_file", "key_file", "allow_plaintext"}
OPTIONAL_KEYS = {"sign_in", "server", "server_ca_file", "server_allow_plaintext", "session_grace_minutes", "readings", "metrics"}
KEYS = REQUIRED_KEYS | OPTIONAL_KEYS
# server: accounts of the server, the keys of this service only while it does not answer. server_only: accounts only.
# server_and_keys: both, always. keys: the keys of this service only, the server is not asked.
SIGN_IN = ("server", "server_only", "server_and_keys", "keys")
DEFAULT_SERVER = "http://127.0.0.1:18190"
READ_TOKEN_VARIABLE = "NEXUSWAVE_MONITORING_READ_TOKEN"
ADMIN_TOKEN_VARIABLE = "NEXUSWAVE_MONITORING_ADMIN_TOKEN"
MIN_TOKEN = 16
MAX_BODY = 16 * 1024
MAX_REPORTS_BODY = 128 * 1024  # the stations and the schedules together
CONTENT_TYPES = {"pdf": "application/pdf", "csv": "text/csv; charset=utf-8", "json": "application/json; charset=utf-8"}
MAX_CONNECTIONS = 32
TIMEOUT_S = 15
WRONG_LIMIT, WRONG_WINDOW_S = 10, 300.0
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


@dataclass(frozen=True)
class WebSettings:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 18195
    cert_file: str = ""
    key_file: str = ""
    allow_plaintext: bool = False
    sign_in: str = "server"
    server: str = ""
    server_ca_file: str = ""
    server_allow_plaintext: bool = False
    session_grace_minutes: int = 5
    readings: tuple[str, ...] = server_readings.READINGS
    metrics: bool = False  # GET /metrics for Prometheus

    @property
    def local(self) -> bool:
        return is_loopback(self.host)


def parse_web_config(data: object) -> WebSettings:
    if not isinstance(data, dict) or not REQUIRED_KEYS <= set(data) <= KEYS:
        raise ValueError("the web configuration has " + ", ".join(sorted(REQUIRED_KEYS)) + " and optionally "
                         + ", ".join(sorted(OPTIONAL_KEYS)))
    data = {**{key: getattr(WebSettings, key) for key in OPTIONAL_KEYS}, **data}
    for key in ("enabled", "allow_plaintext", "server_allow_plaintext", "metrics"):
        if not isinstance(data[key], bool):
            raise ValueError(f"{key} is true or false")
    for key in ("host", "cert_file", "key_file", "server", "server_ca_file"):
        if not isinstance(data[key], str):
            raise ValueError(f"{key} is a text")
    if data["sign_in"] not in SIGN_IN:
        raise ValueError("sign_in is one of " + ", ".join(SIGN_IN))
    grace = data["session_grace_minutes"]
    if isinstance(grace, bool) or not isinstance(grace, int) or not 0 <= grace <= 60:
        raise ValueError("session_grace_minutes is a whole number from 0 to 60")
    wanted = data["readings"]
    if not isinstance(wanted, (list, tuple)) or not all(item in server_readings.READINGS for item in wanted):
        raise ValueError("readings is a list of " + ", ".join(server_readings.READINGS))
    data["readings"] = tuple(item for item in server_readings.READINGS if item in wanted)
    port = data["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port is a whole number from 0 to 65535")
    if not data["host"]:
        raise ValueError("host is an address")
    if bool(data["cert_file"]) != bool(data["key_file"]):
        raise ValueError("cert_file and key_file go together")
    return WebSettings(**data)


def load_web_config(path: Path = CONFIG_FILE) -> WebSettings:
    if path == CONFIG_FILE and not path.is_file():
        return WebSettings()
    return parse_web_config(json.loads(path.read_text(encoding="utf-8")))


def tokens_of(settings: WebSettings, environment: dict[str, str] | None = None) -> tuple[str, str]:
    """The read and administrator tokens, after checking that the settings are safe with them."""
    values = os.environ if environment is None else environment
    read, admin = values.get(READ_TOKEN_VARIABLE, ""), values.get(ADMIN_TOKEN_VARIABLE, "")
    for name, token in ((READ_TOKEN_VARIABLE, read), (ADMIN_TOKEN_VARIABLE, admin)):
        if token and (len(token) < MIN_TOKEN or not token.isascii() or not token.isprintable()):
            raise ValueError(f"{name} needs at least {MIN_TOKEN} printable ASCII characters")
    if read and read == admin:
        raise ValueError("the read token and the administrator token must be different")
    if not settings.local:
        if settings.sign_in == "keys" and not read:
            raise ValueError(f"a web page on {settings.host} needs {READ_TOKEN_VARIABLE}")
        if not settings.cert_file and not settings.allow_plaintext:
            raise ValueError("a web page outside this computer needs cert_file and key_file, or allow_plaintext")
    return read, admin


@dataclass(frozen=True)
class Caller:
    """Who makes a request: a person signed in, the holder of a key, or anyone on an open loopback page."""

    session: Session | None = None
    key: str = ""  # "administrator" or "reader"

    def may(self, roles: tuple[str, ...]) -> bool:
        if self.session is not None:
            return not self.session.degraded and self.session.role in roles
        return self.key == "administrator"


class Refused(Exception):
    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.status, self.error = status, error


class WebServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, settings: WebSettings, station: Station, read_token: str, admin_token: str,
                 clock: Callable[[], float] = time.time, accounts: Accounts | None = None, demo: bool = False) -> None:
        self.settings, self.station, self.clock = settings, station, clock
        self.accounts, self.demo = accounts, demo
        self.read_token, self.admin_token = read_token, admin_token
        self.wrong: dict[str, list[float]] = {}
        self.wrong_lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.context = None
        if settings.cert_file:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.minimum_version = ssl.TLSVersion.TLSv1_2
            self.context.load_cert_chain(settings.cert_file, settings.key_file)
        if ":" in settings.host:
            self.address_family = socket.AF_INET6
        super().__init__((settings.host, settings.port), Handler)

    def server_bind(self) -> None:  # as HTTPServer, without the reverse lookup of the address: it can block
        socketserver.TCPServer.server_bind(self)

    def get_request(self):
        sock, address = self.socket.accept()
        sock.settimeout(TIMEOUT_S)
        if self.context is not None:  # the handshake happens in the thread of the connection
            sock = self.context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False)
        return sock, address

    def process_request(self, request, client_address) -> None:
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address) -> None:  # a client that goes away is not worth a traceback
        error = sys.exc_info()[1]
        if not isinstance(error, (OSError, ssl.SSLError)):
            print(f"web: {type(error).__name__}: {error}", file=sys.stderr, flush=True)

    def keys_accepted(self) -> bool:
        if self.settings.sign_in in ("keys", "server_and_keys"):
            return True
        if self.settings.sign_in == "server_only" or self.accounts is None:
            return False
        return not self.accounts.reachable()

    def blocked(self, address: str) -> bool:
        with self.wrong_lock:
            since = time.monotonic() - WRONG_WINDOW_S
            recent = [at for at in self.wrong.get(address, []) if at > since]
            if recent:
                self.wrong[address] = recent
            else:
                self.wrong.pop(address, None)
            return len(recent) >= WRONG_LIMIT

    def note_wrong(self, address: str) -> None:
        with self.wrong_lock:
            if len(self.wrong) >= 1024 and address not in self.wrong:
                self.wrong.clear()
            self.wrong.setdefault(address, []).append(time.monotonic())


class Handler(BaseHTTPRequestHandler):
    server: WebServer
    server_version = "NEXUSWAVE-MONITORING"
    sys_version = ""
    timeout = TIMEOUT_S

    def log_message(self, *arguments) -> None:  # requests are not logged: the page asks every few seconds
        pass

    def _reply(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for name, value in {**HEADERS, **(extra or {})}.items():
            self.send_header(name, value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, value: Any, extra: dict[str, str] | None = None) -> None:
        self._reply(status, json.dumps(value, allow_nan=False).encode(), "application/json; charset=utf-8", extra)

    def _host_allowed(self) -> bool:
        """On the loopback only its own names are answered, so that a foreign name pointed at it reads nothing."""
        if not self.server.settings.local:
            return True
        host = self.headers.get("Host", "")
        name = host[1:].split("]")[0] if host.startswith("[") else host.rsplit(":", 1)[0]
        return name in ("localhost", "127.0.0.1", "::1", self.server.settings.host)

    def _bearer(self) -> str:
        header = self.headers.get("Authorization", "")
        return header[7:] if header.startswith("Bearer ") else ""

    def _identify(self, fresh: bool = False) -> Caller | None:
        """The caller, or None for a request with no token. A token that is not good is refused here."""
        server, address = self.server, self.client_address[0]
        if server.blocked(address):
            raise Refused(429, "too_many_attempts")
        token = self._bearer()
        if not token:
            return None
        given = token.encode()
        admin = bool(server.admin_token) and hmac.compare_digest(given, server.admin_token.encode())
        reader = bool(server.read_token) and hmac.compare_digest(given, server.read_token.encode())
        if admin or reader:
            if not server.keys_accepted():
                raise Refused(401, "keys_not_accepted")
            return Caller(key="administrator" if admin else "reader")
        if server.accounts is not None:
            session = server.accounts.session(token, fresh)
            if session is not None:
                return Caller(session=session)
        server.note_wrong(address)
        raise Refused(401, "wrong_token")

    def _reader(self) -> Caller:
        caller = self._identify()
        if caller is not None:
            return caller
        if self.server.settings.sign_in != "keys":
            raise Refused(401, "sign_in_needed")
        if self.server.read_token:
            raise Refused(401, "token_needed")
        return Caller()

    def _writer(self, roles: tuple[str, ...]) -> Caller:
        keys_only = self.server.settings.sign_in == "keys"
        caller = self._identify(fresh=True)
        if keys_only and not self.server.admin_token:
            raise Refused(403, "changes_closed")
        if caller is None:
            raise Refused(401, "administrator_needed" if keys_only else "sign_in_needed")
        if caller.may(roles):
            return caller
        if caller.session is None:
            raise Refused(403, "administrator_needed")
        if caller.session.degraded:
            raise Refused(503, "server_unreachable")
        raise Refused(403, "role_not_allowed")

    def _about(self) -> dict[str, Any]:
        """What the page needs before anyone signs in; with a token, also who is signed in."""
        server = self.server
        mode = server.settings.sign_in
        try:
            caller = self._identify()
        except Refused as refused:
            if refused.status == 429:
                raise
            caller = None
        session = None if caller is None else caller.session
        signed = None
        if session is not None:
            signed = {"name": session.name, "role": session.role, "read_only": session.degraded}
        elif caller is not None:
            signed = {"name": "", "role": caller.key, "read_only": caller.key != "administrator"}
        return {
            "sign_in": mode,
            "accounts": mode != "keys",
            "server_reachable": server.accounts.reachable() if server.accounts is not None else None,
            "keys_accepted": server.keys_accepted(),
            "open": mode == "keys" and not server.read_token,
            "signed_in": signed,
            "readings": list(server.settings.readings) if mode != "keys" or server.demo else [],
        }

    def _body(self, most: int = MAX_BODY) -> Any:
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise Refused(415, "not_json")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > most:
            raise Refused(413, "too_long")
        try:
            return json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            raise Refused(400, "rejected") from None

    def _handle(self, work: Callable[[str, dict[str, str]], None]) -> None:
        try:
            if not self._host_allowed():
                raise Refused(421, "wrong_host")
            parts = urlsplit(self.path)
            query = {key: values[-1] for key, values in parse_qs(parts.query, max_num_fields=10).items()}
            work(parts.path, query)
        except Refused as refused:
            self._json(refused.status, {"error": refused.error})
        except ValueError as error:
            self._json(400, {"error": "rejected", "detail": str(error)[:200]})
        except sqlite3.Error:
            self._json(503, {"error": "history_unavailable"})

    def do_GET(self) -> None:
        self._handle(self._get)

    do_HEAD = do_GET

    def do_PUT(self) -> None:
        self._handle(self._put)

    def do_POST(self) -> None:
        self._handle(self._post)

    def do_DELETE(self) -> None:
        self._handle(self._delete)

    def _get(self, path: str, query: dict[str, str]) -> None:
        if path in STATIC:
            name, content_type = STATIC[path]
            self._reply(200, (STATIC_FOLDER / name).read_bytes(), content_type)
            return
        if path == "/metrics" and self.server.settings.metrics:
            self._reader()
            station = self.server.station
            with station.lock:
                text = metrics.render(station.status(self.server.clock()))
            self._reply(200, text.encode(), metrics.CONTENT_TYPE)
            return
        if not path.startswith("/api/"):
            raise Refused(404, "not_found")
        if path == "/api/session":
            self._json(200, self._about())
            return
        caller = self._reader()
        station, now = self.server.station, self.server.clock()
        if path == "/api/server":
            self._json(200, self._server_readings(caller, query.get("node", ""), now))
            return
        if path.startswith("/api/reports/files/"):
            name = path.removeprefix("/api/reports/files/")
            with station.lock:
                body = station.reports.file(name)
            if body is None:
                raise Refused(404, "not_found")
            self._download(name, body)
            return
        with station.lock:
            if path == "/api/status":
                may = {"settings": caller.may(SETTINGS_ROLES), "silences": caller.may(SILENCE_ROLES)}
                answer = {**station.status(now), "version": __version__, "may": may, "changes_open": any(may.values())}
            elif path == "/api/series":
                answer = {"series": station.history.index()}
            elif path == "/api/history":
                hours = int(query.get("hours", "1"))
                if not 1 <= hours <= 8760:
                    raise ValueError("hours is a whole number from 1 to 8760")
                answer = station.history.query(query.get("node", ""), query.get("metric", ""), hours, now)
                answer["limits"] = [row for row in station.settings.table()
                                    if row["metric"] == answer["metric"] and row["enabled"]]
                if self._wants_csv(query, station):
                    self._download(re.sub(r"[^A-Za-z0-9_.-]", "-", f"nexuswave-{answer['node_id']}-{answer['metric']}")[:120] + ".csv",
                                   export.points_csv(answer).encode("utf-8"))
                    return
            elif path == "/api/alarms/log":
                node, severity = query.get("node", ""), query.get("severity", "")
                if severity and severity not in SEVERITIES:
                    raise ValueError("severity is one of " + ", ".join(SEVERITIES))
                answer = {"log": station.history.log(200, node, severity)}
                if self._wants_csv(query, station):
                    self._download("nexuswave-alarms.csv",
                                   export.log_csv(station.history.log(MAX_LOG, node, severity)).encode("utf-8"))
                    return
            elif path in ("/api/report", "/api/compare"):
                period, date = query.get("period", "day"), query.get("date", "")
                reports = station.reports
                if path == "/api/compare":
                    if not reports.config["comparison"]:
                        raise Refused(403, "comparison_off")
                    answer = reports.comparison(period, date, now)
                else:
                    answer = reports.report(period, date, query.get("station", ""), now)
                wanted = query.get("format", "")
                if wanted:
                    if wanted not in export.FORMATS:
                        raise ValueError("format is one of " + ", ".join(export.FORMATS))
                    if not reports.config["export"]:
                        raise Refused(403, "export_off")
                    kind = "comparison" if path == "/api/compare" else "report"
                    self._download(f"nexuswave-{kind}-{answer['date']}.{wanted}",
                                   export.render(answer, wanted, query.get("lang", "en")))
                    return
            elif path == "/api/reports":
                answer = station.reports.view()
            elif path == "/api/settings":
                answer = {"limits": station.settings.table(), "retention_hours": station.settings.retention_hours,
                          "summary_days": station.settings.summary_days}
            else:
                raise Refused(404, "not_found")
        self._json(200, answer)

    def _wants_csv(self, query: dict[str, str], station: Station) -> bool:
        """Whether a list is asked as a file; the switch of the downloads applies."""
        wanted = query.get("format", "")
        if not wanted:
            return False
        if wanted != "csv":
            raise ValueError("format is csv")
        if not station.reports.config["export"]:
            raise Refused(403, "export_off")
        return True

    def _download(self, name: str, body: bytes) -> None:
        self._reply(200, body, CONTENT_TYPES[name.rsplit(".", 1)[-1]],
                    {"Content-Disposition": f'attachment; filename="{name}"'})

    def _server_readings(self, caller: Caller, node: str, now: float) -> dict[str, Any]:
        """Only a signed in person sees them, with the own token: the server decides what that account may read."""
        wanted, accounts = self.server.settings.readings, self.server.accounts
        if self.server.demo:
            return server_readings.demo(wanted, now)
        if caller.session is None or accounts is None:
            return server_readings.unavailable("needs_account", wanted)
        return server_readings.collect(accounts.api, caller.session.server_token, wanted, node)

    def _audit(self, what: str) -> None:
        print(f"web: {self.client_address[0]} {what}", file=sys.stderr, flush=True)

    def _put(self, path: str, query: dict[str, str]) -> None:
        if path not in ("/api/settings", "/api/reports"):
            raise Refused(404, "not_found")
        caller = self._writer(SETTINGS_ROLES)
        body = self._body(MAX_REPORTS_BODY if path == "/api/reports" else MAX_BODY)
        station = self.server.station
        with station.lock:
            if path == "/api/reports":
                try:
                    station.reports.change(body, self.server.clock())
                except OSError:
                    raise Refused(503, "history_unavailable") from None
            else:
                station.change_settings(body, self.server.clock())
        self._audit(f"{self._who(caller)} changed the settings: " + json.dumps(body)[:500])
        self._json(200, {"ok": True})

    def _sign_in(self) -> None:
        server, address = self.server, self.client_address[0]
        if server.accounts is None:
            raise Refused(404, "not_found")
        if server.blocked(address):
            raise Refused(429, "too_many_attempts")
        body = self._body()
        if not isinstance(body, dict) or set(body) - {"name", "password", "code"}:
            raise Refused(400, "rejected")
        name, password, code = body.get("name"), body.get("password"), body.get("code", "")
        if not (isinstance(name, str) and isinstance(password, str) and isinstance(code, str)
                and 0 < len(name) <= 64 and 0 < len(password) <= 128 and len(code) <= 64):
            raise Refused(400, "rejected")
        try:
            token, session = server.accounts.sign_in(name, password, code)
        except SignInRefused as refused:
            if refused.error == "wrong_account":
                server.note_wrong(address)
            raise Refused(refused.status, refused.error) from None
        self._audit(f"signed in as {json.dumps(session.name)}")
        self._json(200, {"token": token, "name": session.name, "role": session.role})

    def _who(self, caller: Caller) -> str:
        return json.dumps(caller.session.name) if caller.session is not None else "the administrator key"

    def _post(self, path: str, query: dict[str, str]) -> None:
        if path == "/api/signin":
            self._sign_in()
            return
        if path == "/api/signout":
            if self.server.accounts is not None and self._bearer():
                self.server.accounts.sign_out(self._bearer())
            self._json(200, {"ok": True})
            return
        if path != "/api/silences":
            raise Refused(404, "not_found")
        caller = self._writer(SILENCE_ROLES)
        body = self._body()
        station = self.server.station
        with station.lock:
            item = station.settings.add_silence(body, self.server.clock())
        self._audit(f"{self._who(caller)} added a silence: {json.dumps(item)}")
        self._json(201, item)

    def _delete(self, path: str, query: dict[str, str]) -> None:
        if not path.startswith("/api/silences/"):
            raise Refused(404, "not_found")
        caller = self._writer(SILENCE_ROLES)
        station = self.server.station
        with station.lock:
            removed = station.settings.remove_silence(path.removeprefix("/api/silences/"))
        if not removed:
            raise Refused(404, "not_found")
        self._audit(f"{self._who(caller)} removed a silence")
        self._json(200, {"ok": True})


def start(settings: WebSettings, station: Station, environment: dict[str, str] | None = None,
          server_url: str = DEFAULT_SERVER, demo: bool = False) -> WebServer:
    """The server, already answering in its own thread. `server_url` is used unless the settings name another one."""
    if demo:  # there is no server to sign in to
        settings = replace(settings, sign_in="keys")
    read, admin = tokens_of(settings, environment)
    accounts = None
    if settings.sign_in != "keys":
        api = ServerApi(settings.server or server_url, settings.server_ca_file, settings.server_allow_plaintext)
        accounts = Accounts(api, settings.session_grace_minutes * 60)
    server = WebServer(settings, station, read, admin, accounts=accounts, demo=demo)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
