"""NEXUSWAVE-MONITORING - signing in to the web page with the accounts of NEXUSWAVE-SERVER.

The server decides: name, password and, when the account has it, the code of the second factor go to its login route and
nothing is checked or kept here. The token the server answers stays in this process; the browser gets another one that
only this process knows. The account is asked again from time to time, so that a removed account, a new password or a new
role takes effect. Nothing is written to disk.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

TIMEOUT_S = 5.0
MAX_ANSWER = 4 * 1024 * 1024
CHECK_S = 30.0  # an account is asked again after this long, and before every change
PROBE_S = 5.0  # how long "the server answers" is believed
IDLE_S = 30 * 60
MAX_S = 12 * 60 * 60
MAX_SESSIONS = 64
ROLES = ("admin", "technician", "operator", "observer")
SETTINGS_ROLES = ("admin", "technician")  # limits and retention
SILENCE_ROLES = ("admin", "technician", "operator")


class Unreachable(Exception):
    """The server does not answer."""


class SignInRefused(Exception):
    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.status, self.error = status, error


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *arguments, **keywords):  # a password or a token never follows a redirection
        return None


class ServerApi:
    """The calls made to the server with the credentials of a person."""

    def __init__(self, url: str, ca_file: str = "", allow_plaintext: bool = False) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise ValueError("the server address starts with http:// or https:// and holds no account")
        if parts.scheme == "http" and not is_loopback(parts.hostname) and not allow_plaintext:
            raise ValueError("signing in to a server outside this computer needs https://, or server_allow_plaintext")
        self.url = url.rstrip("/")
        handlers: list[urllib.request.BaseHandler] = [urllib.request.ProxyHandler({}), _NoRedirect()]
        if parts.scheme == "https":
            context = ssl.create_default_context(cafile=ca_file or None)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            handlers.append(urllib.request.HTTPSHandler(context=context))
        self.opener = urllib.request.build_opener(*handlers)

    def request(self, path: str, token: str | None = None, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """The status and the object answered; a GET without a body, a POST with one. Raises Unreachable."""
        headers = {"authorization": f"Bearer {token}"} if token else {}
        data = None
        if body is not None:
            headers["content-type"] = "application/json"
            data = json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            try:
                with self.opener.open(request, timeout=TIMEOUT_S) as response:  # the scheme was checked
                    status, raw = response.status, response.read(MAX_ANSWER + 1)
            except urllib.error.HTTPError as error:
                with error:
                    status, raw = error.code, error.read(MAX_ANSWER + 1)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise Unreachable(str(error)) from None
        if status in (502, 503, 504) and b"no_storage" not in raw[:200]:  # a proxy in front of a server that is down
            raise Unreachable(f"status {status}")
        try:
            answer = json.loads(raw) if len(raw) <= MAX_ANSWER else None
        except (ValueError, RecursionError):
            answer = None
        return status, answer if isinstance(answer, dict) else {}


@dataclass(frozen=True)
class Session:
    name: str
    role: str
    server_token: str
    created: float
    used: float
    checked: float
    degraded: bool = False  # the server cannot be asked now: reading only


def _key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


class Accounts:
    def __init__(self, api: ServerApi, grace_s: float = 300.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.api, self.grace_s, self.clock = api, grace_s, clock
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()
        self.probe: tuple[float, bool] | None = None

    def reachable(self) -> bool:
        now = self.clock()
        with self.lock:
            if self.probe is not None and now - self.probe[0] < PROBE_S:
                return self.probe[1]
        try:
            self.api.request("/healthz")
            answers = True
        except Unreachable:
            answers = False
        with self.lock:
            self.probe = (now, answers)
        return answers

    def sign_in(self, name: str, password: str, code: str = "") -> tuple[str, Session]:
        body = {"name": name, "password": password, **({"code": code} if code else {})}
        try:
            status, answer = self.api.request("/api/v1/login", body=body)
        except Unreachable:
            with self.lock:
                self.probe = (self.clock(), False)
            raise SignInRefused(503, "server_unreachable") from None
        if status != 200:
            if status == 401:
                raise SignInRefused(401, "code_required" if answer.get("error") == "code_required" else "wrong_account")
            if status == 429:
                raise SignInRefused(429, "too_many_attempts")
            if status == 503:
                raise SignInRefused(503, "server_no_accounts")
            raise SignInRefused(502, "server_refused")
        token, user, role = answer.get("token"), answer.get("name"), answer.get("role")
        if not isinstance(token, str) or not token or not isinstance(user, str) or role not in ROLES:
            raise SignInRefused(502, "server_refused")
        now = self.clock()
        session = Session(user[:64], role, token, now, now, now)
        own = secrets.token_urlsafe(32)
        with self.lock:
            self.probe = (now, True)
            self._expire(now)
            while len(self.sessions) >= MAX_SESSIONS:
                del self.sessions[min(self.sessions, key=lambda key: self.sessions[key].used)]
            self.sessions[_key(own)] = session
        return own, session

    def _expire(self, now: float) -> None:
        for key, session in list(self.sessions.items()):
            if now - session.used > IDLE_S or now - session.created > MAX_S:
                del self.sessions[key]

    def session(self, token: str, fresh: bool = False) -> Session | None:
        """The session of a token of this process, checked with the server; None when there is none or it has ended.

        `fresh` asks the server now, for a change."""
        key, now = _key(token), self.clock()
        with self.lock:
            self._expire(now)
            session = self.sessions.get(key)
        if session is None:
            return None
        if fresh or session.degraded or now - session.checked >= CHECK_S:
            try:
                status, answer = self.api.request("/api/v1/me", session.server_token)
            except Unreachable:
                status, answer = 0, {}
            if status == 401:
                self.drop(token)
                return None
            if status == 200 and answer.get("role") in ROLES:
                session = replace(session, role=answer["role"], checked=now, degraded=False)
            elif now - session.checked < self.grace_s:
                session = replace(session, degraded=True)
            else:
                self.drop(token)
                return None
        session = replace(session, used=now)
        with self.lock:
            if key not in self.sessions:  # signed out meanwhile
                return None
            self.sessions[key] = session
        return session

    def sign_out(self, token: str) -> None:
        session = self.drop(token)
        if session is not None:
            try:
                self.api.request("/api/v1/logout", session.server_token, {})
            except Unreachable:
                pass  # the server ends it by itself when it is not used

    def drop(self, token: str) -> Session | None:
        with self.lock:
            return self.sessions.pop(_key(token), None)
