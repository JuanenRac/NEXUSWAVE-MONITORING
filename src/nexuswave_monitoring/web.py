"""NEXUSWAVE-MONITORING - the web page of the service and its HTTP interface. Off as shipped.

Listens on the loopback unless told otherwise. On another address it needs a read token and HTTPS (or an explicit
choice). Changes need the administrator token; without one nothing can be changed. Tokens come from the environment.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import socket
import socketserver
import sqlite3
import ssl
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from nexuswave_monitoring import __version__
from nexuswave_monitoring.history import report_csv
from nexuswave_monitoring.station import Station

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "web.json"
STATIC_FOLDER = Path(__file__).resolve().parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/i18n.json": ("i18n.json", "application/json; charset=utf-8"),
}
KEYS = {"enabled", "host", "port", "cert_file", "key_file", "allow_plaintext"}
READ_TOKEN_VARIABLE = "NEXUSWAVE_MONITORING_READ_TOKEN"
ADMIN_TOKEN_VARIABLE = "NEXUSWAVE_MONITORING_ADMIN_TOKEN"
MIN_TOKEN = 16
MAX_BODY = 16 * 1024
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

    @property
    def local(self) -> bool:
        if self.host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return False


def parse_web_config(data: object) -> WebSettings:
    if not isinstance(data, dict) or set(data) != KEYS:
        raise ValueError("the web configuration has exactly " + ", ".join(sorted(KEYS)))
    for key in ("enabled", "allow_plaintext"):
        if not isinstance(data[key], bool):
            raise ValueError(f"{key} is true or false")
    for key in ("host", "cert_file", "key_file"):
        if not isinstance(data[key], str):
            raise ValueError(f"{key} is a text")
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
        if not read:
            raise ValueError(f"a web page on {settings.host} needs {READ_TOKEN_VARIABLE}")
        if not settings.cert_file and not settings.allow_plaintext:
            raise ValueError("a web page outside this computer needs cert_file and key_file, or allow_plaintext")
    return read, admin


class Refused(Exception):
    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.status, self.error = status, error


class WebServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, settings: WebSettings, station: Station, read_token: str, admin_token: str,
                 clock: Callable[[], float] = time.time) -> None:
        self.settings, self.station, self.clock = settings, station, clock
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

    def _authorize(self, write: bool) -> None:
        address = self.client_address[0]
        if self.server.blocked(address):
            raise Refused(429, "too_many_attempts")
        header = self.headers.get("Authorization", "")
        token = header[7:].encode() if header.startswith("Bearer ") else b""
        admin = bool(self.server.admin_token) and hmac.compare_digest(token, self.server.admin_token.encode())
        reader = bool(self.server.read_token) and hmac.compare_digest(token, self.server.read_token.encode())
        if token and not (admin or reader):
            self.server.note_wrong(address)
            raise Refused(401, "wrong_token")
        if write:
            if not self.server.admin_token:
                raise Refused(403, "changes_closed")
            if not admin:
                raise Refused(403 if reader else 401, "administrator_needed")
        elif self.server.read_token and not (admin or reader):
            raise Refused(401, "token_needed")

    def _body(self) -> Any:
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise Refused(415, "not_json")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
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
        if not path.startswith("/api/"):
            raise Refused(404, "not_found")
        self._authorize(write=False)
        station, now = self.server.station, self.server.clock()
        with station.lock:
            if path == "/api/status":
                answer = {**station.status(now), "version": __version__, "changes_open": bool(self.server.admin_token)}
            elif path == "/api/series":
                answer = {"series": station.history.index()}
            elif path == "/api/history":
                hours = int(query.get("hours", "1"))
                if not 1 <= hours <= 8760:
                    raise ValueError("hours is a whole number from 1 to 8760")
                answer = station.history.query(query.get("node", ""), query.get("metric", ""), hours, now)
                answer["limits"] = [row for row in station.settings.table()
                                    if row["metric"] == answer["metric"] and row["enabled"]]
            elif path == "/api/alarms/log":
                answer = {"log": station.history.log()}
            elif path == "/api/report":
                answer = station.history.report(query.get("period", "day"), query.get("date", ""), now)
                if query.get("format") == "csv":
                    name = f"nexuswave-report-{answer['date']}.csv"
                    self._reply(200, report_csv(answer).encode("utf-8"), "text/csv; charset=utf-8",
                                {"Content-Disposition": f'attachment; filename="{name}"'})
                    return
            elif path == "/api/settings":
                answer = {"limits": station.settings.table(), "retention_hours": station.settings.retention_hours,
                          "summary_days": station.settings.summary_days}
            else:
                raise Refused(404, "not_found")
        self._json(200, answer)

    def _audit(self, what: str) -> None:
        print(f"web: {self.client_address[0]} {what}", file=sys.stderr, flush=True)

    def _put(self, path: str, query: dict[str, str]) -> None:
        if path != "/api/settings":
            raise Refused(404, "not_found")
        self._authorize(write=True)
        body = self._body()
        station = self.server.station
        with station.lock:
            station.change_settings(body, self.server.clock())
        self._audit("changed the settings: " + json.dumps(body)[:500])
        self._json(200, {"ok": True})

    def _post(self, path: str, query: dict[str, str]) -> None:
        if path != "/api/silences":
            raise Refused(404, "not_found")
        self._authorize(write=True)
        body = self._body()
        station = self.server.station
        with station.lock:
            item = station.settings.add_silence(body, self.server.clock())
        self._audit(f"added a silence: {json.dumps(item)}")
        self._json(201, item)

    def _delete(self, path: str, query: dict[str, str]) -> None:
        if not path.startswith("/api/silences/"):
            raise Refused(404, "not_found")
        self._authorize(write=True)
        station = self.server.station
        with station.lock:
            removed = station.settings.remove_silence(path.removeprefix("/api/silences/"))
        if not removed:
            raise Refused(404, "not_found")
        self._audit("removed a silence")
        self._json(200, {"ok": True})


def start(settings: WebSettings, station: Station, environment: dict[str, str] | None = None) -> WebServer:
    """The server, already answering in its own thread."""
    read, admin = tokens_of(settings, environment)
    server = WebServer(settings, station, read, admin)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
