"""NEXUSWAVE-MONITORING - readings taken from the nodes over MQTT. Off unless the settings file turns it on.

A small MQTT 3.1.1 subscriber (standard library only, QoS 0) and the checks every message has to pass before it is a
reading: the topic, the size, the JSON and the exact form of the contract.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import json
import os
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from nexuswave_monitoring.service import _number

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "mqtt.json"
KEYS = {"enabled", "url", "username", "password_file", "ca_file", "allow_plaintext", "client_id", "keepalive_s",
        "max_message_bytes"}
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
TELEMETRY_FILTERS = tuple(f"nexuswave/+/audio/{kind}/status" for kind in ("mpx", "source", "processing"))
CHAIN_FILTER = "nexuswave/+/chain"
TELEMETRY_TOPIC = re.compile(r"nexuswave/([a-z0-9][a-z0-9-]{0,62})/(audio)/(mpx|source|processing)/(status)")
CHAIN_TOPIC = re.compile(r"nexuswave/([a-z0-9][a-z0-9-]{0,62})/chain")
METRIC = re.compile(r"[a-z][a-z0-9_]{0,63}")
MAX_METRICS = 32
ENVELOPE = {"schema_version", "msg_type", "msg_id", "timestamp_ms", "source", "payload"}
ENVELOPE_OPTIONAL = {"destination", "correlation_id", "expires_ms", "result"}
CHAIN_KEYS = {"node_id", "level_dbfs", "clock_drift_ppm", "rtp", "peak_limiter", "rds", "updated_ms"}
MAX_CHAIN_BYTES = 4096
CHAIN_STALE_MS = 10_000
CHAIN_MAX_SKEW_MS = 5000
MAX_BACKOFF_S = 30.0


@dataclass(frozen=True)
class MqttSettings:
    enabled: bool
    host: str
    port: int
    tls: bool
    username: str
    password_file: str
    ca_file: str
    client_id: str
    keepalive_s: int
    max_message_bytes: int


def parse_mqtt_config(data: Any) -> MqttSettings:
    """Reads the settings strictly: an unknown or missing setting or a wrong value is a ValueError."""
    if not isinstance(data, dict) or set(data) != KEYS:
        raise ValueError("the MQTT configuration has exactly " + ", ".join(sorted(KEYS)))
    for key in ("enabled", "allow_plaintext"):
        if not isinstance(data[key], bool):
            raise ValueError(f"{key} must be true or false")
    for key in ("url", "username", "password_file", "ca_file", "client_id"):
        if not isinstance(data[key], str):
            raise ValueError(f"{key} must be text")
    for key, low, high in (("keepalive_s", 5, 3600), ("max_message_bytes", 256, 65536)):
        if type(data[key]) is not int or not low <= data[key] <= high:
            raise ValueError(f"{key} must be a whole number from {low} to {high}")
    try:
        url = urlsplit(data["url"])
        port = url.port
    except ValueError:
        raise ValueError("url is not an address") from None
    if url.scheme not in ("mqtt", "mqtts") or not url.hostname:
        raise ValueError("url starts with mqtt:// or mqtts:// and names a host")
    if url.username is not None or url.password is not None:
        raise ValueError("the account does not go in url: use username and password_file")
    tls = url.scheme == "mqtts"
    if not tls and url.hostname not in LOOPBACK and not data["allow_plaintext"]:
        raise ValueError("an unencrypted broker outside this computer needs allow_plaintext; use mqtts://")
    if data["ca_file"] and not tls:
        raise ValueError("ca_file needs an mqtts:// url")
    if data["password_file"] and not data["username"]:
        raise ValueError("password_file needs a username")
    if not data["client_id"]:
        raise ValueError("client_id is empty")
    return MqttSettings(data["enabled"], url.hostname, port or (8883 if tls else 1883), tls, data["username"],
                        data["password_file"], data["ca_file"], data["client_id"], data["keepalive_s"],
                        data["max_message_bytes"])


def load_mqtt_config(path: Path = CONFIG_FILE) -> MqttSettings:
    return parse_mqtt_config(json.loads(path.read_text(encoding="utf-8")))


def password_of(settings: MqttSettings) -> str:
    """NEXUSWAVE_MQTT_PASSWORD, or the one line of password_file; empty when there is none."""
    password = os.environ.get("NEXUSWAVE_MQTT_PASSWORD", "")
    if settings.password_file:
        if password:
            raise ValueError("set NEXUSWAVE_MQTT_PASSWORD or password_file, not both")
        password = Path(settings.password_file).read_text(encoding="utf-8").rstrip("\r\n")
        if not password or "\n" in password:
            raise ValueError("password_file holds one line with the password")
    if password and not settings.username:
        raise ValueError("the MQTT password needs a username")
    return password


def _no_constant(name: str) -> float:
    raise ValueError(f"{name} is not JSON")


def _object(payload: bytes, limit: int) -> dict[str, Any] | None:
    if len(payload) > limit:
        return None
    try:
        value = json.loads(payload.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _count(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**53


def telemetry_from(topic: str, payload: bytes, max_bytes: int) -> dict[str, Any] | None:
    """The envelope of a telemetry message, when the topic, the envelope and the payload agree; or None."""
    match = TELEMETRY_TOPIC.fullmatch(topic)
    message = _object(payload, max_bytes) if match else None
    if match is None or message is None:
        return None
    node = match[1]
    if not ENVELOPE <= set(message) <= ENVELOPE | ENVELOPE_OPTIONAL:
        return None
    if (message["schema_version"] != "0.0.1" or message["msg_type"] != ".".join(match.group(2, 3, 4))
            or not isinstance(message["msg_id"], str) or not _count(message["timestamp_ms"]) or message["source"] != node):
        return None
    body = message["payload"]
    if not isinstance(body, dict) or not {"node_id", "metrics"} <= set(body) <= {"node_id", "metrics", "simulated"}:
        return None
    metrics = body["metrics"]
    if body["node_id"] != node or not isinstance(body.get("simulated", False), bool):
        return None
    if not isinstance(metrics, dict) or len(metrics) > MAX_METRICS:
        return None
    if not all(METRIC.fullmatch(name) and _number(value) for name, value in metrics.items()):
        return None
    return message


def chain_node_from(topic: str, payload: bytes, now_ms: float) -> dict[str, Any] | None:
    """The status a node publishes on its chain topic (ChainNode of the contract), when it is recent; or None."""
    match = CHAIN_TOPIC.fullmatch(topic)
    node = _object(payload, MAX_CHAIN_BYTES) if match else None
    if match is None or node is None or set(node) != CHAIN_KEYS or node["node_id"] != match[1]:
        return None
    level, drift, rtp = node["level_dbfs"], node["clock_drift_ppm"], node["rtp"]
    limiter, rds, updated = node["peak_limiter"], node["rds"], node["updated_ms"]
    if not _number(level) or level > 0 or not _number(drift):
        return None
    if not isinstance(rtp, dict) or set(rtp) != {"received", "lost", "reordered"} or not all(map(_count, rtp.values())):
        return None
    if (not isinstance(limiter, dict) or set(limiter) != {"enabled", "active"}
            or not all(isinstance(value, bool) for value in limiter.values())
            or (limiter["active"] and not limiter["enabled"])):
        return None
    if not isinstance(rds, dict) or set(rds) != {"pi", "ps"}:
        return None
    if (not isinstance(rds["pi"], str) or re.fullmatch("[0-9A-F]{4}", rds["pi"]) is None
            or not isinstance(rds["ps"], str) or len(rds["ps"]) > 8):
        return None
    if not _count(updated) or not now_ms - CHAIN_STALE_MS <= updated <= now_ms + CHAIN_MAX_SKEW_MS:
        return None
    return node


def _length(value: int) -> bytes:
    out = bytearray()
    while True:
        value, digit = divmod(value, 128)
        out.append(digit | (128 if value else 0))
        if not value:
            return bytes(out)


def _text(value: str) -> bytes:
    data = value.encode("utf-8")
    if len(data) > 65535:
        raise ValueError("a text of the MQTT settings is too long")
    return len(data).to_bytes(2, "big") + data


def packet(first: int, body: bytes) -> bytes:
    return bytes([first]) + _length(len(body)) + body


class Packets:
    """Splits the bytes of the connection into packets. One longer than `limit` is thrown away as it arrives."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.data = bytearray()
        self.skip = 0
        self.dropped = 0

    def feed(self, chunk: bytes) -> list[tuple[int, bytes]]:
        self.data += chunk
        found: list[tuple[int, bytes]] = []
        while True:
            if self.skip:
                step = min(self.skip, len(self.data))
                del self.data[:step]
                self.skip -= step
                if self.skip:
                    return found
            size, at = 0, 1
            while True:
                if at >= len(self.data):
                    return found
                size |= (self.data[at] & 127) << (7 * (at - 1))
                more = self.data[at] & 128
                at += 1
                if not more:
                    break
                if at > 4:
                    raise ValueError("the broker sent a malformed length")
            if size > self.limit:
                del self.data[:at]
                self.skip = size
                self.dropped += 1
                continue
            if len(self.data) < at + size:
                return found
            found.append((self.data[0], bytes(self.data[at:at + size])))
            del self.data[:at + size]


class Subscriber:
    """Keeps one connection with the broker and hands over what arrives, until `stop` is set."""

    def __init__(self, settings: MqttSettings, password: str, filters: tuple[str, ...],
                 on_message: Callable[[str, bytes, bool], None], log: Callable[[str], None]) -> None:
        self.settings = settings
        self.password = password
        self.filters = filters
        self.on_message = on_message
        self.log = log
        self.context: ssl.SSLContext | None = None
        if settings.tls:  # the certificate and the name of the broker are always checked
            self.context = ssl.create_default_context(cafile=settings.ca_file or None)
        self.stop = threading.Event()
        self.subscribed = threading.Event()
        self.dropped = 0  # packets longer than the limit

    def run(self) -> None:
        wait = 1.0
        while not self.stop.is_set():
            try:
                self._session()
            except (OSError, ValueError) as error:
                if self.stop.is_set():
                    break
                self.log(f"MQTT: {error}")
            if self.subscribed.is_set():
                wait = 1.0
                self.subscribed.clear()
            if self.stop.wait(wait):
                break
            wait = min(wait * 2, MAX_BACKOFF_S)

    def _connect_packet(self) -> bytes:
        settings = self.settings
        flags, tail = 0x02, _text(settings.client_id)  # a clean session
        if settings.username:
            flags |= 0x80
            tail += _text(settings.username)
        if self.password:
            flags |= 0x40
            tail += _text(self.password)
        return packet(0x10, _text("MQTT") + bytes([4, flags]) + settings.keepalive_s.to_bytes(2, "big") + tail)

    def _session(self) -> None:
        settings = self.settings
        link: socket.socket = socket.create_connection((settings.host, settings.port), timeout=10)
        try:
            if self.context is not None:
                link = self.context.wrap_socket(link, server_hostname=settings.host)
            link.sendall(self._connect_packet())
            link.settimeout(1.0)
            self._talk(link)
        finally:
            link.close()

    def _talk(self, link: socket.socket) -> None:
        packets = Packets(self.settings.max_message_bytes + 512)  # the topic travels in the same packet
        keepalive = self.settings.keepalive_s
        heard = spoken = time.monotonic()
        dropped = 0
        while not self.stop.is_set():
            now = time.monotonic()
            if now - heard > keepalive * 1.5:
                raise OSError("the broker stopped answering")
            if now - spoken > keepalive / 2:
                link.sendall(packet(0xC0, b""))
                spoken = now
            try:
                chunk = link.recv(8192)
            except TimeoutError:
                continue
            if not chunk:
                raise OSError("the broker closed the connection")
            heard = time.monotonic()
            for first, body in packets.feed(chunk):
                self._take(link, first, body)
            self.dropped += packets.dropped - dropped
            dropped = packets.dropped
        link.sendall(packet(0xE0, b""))

    def _take(self, link: socket.socket, first: int, body: bytes) -> None:
        kind = first >> 4
        if kind == 2:  # CONNACK
            if len(body) != 2 or body[1] != 0:
                raise OSError(f"the broker refused the connection (code {body[-1] if body else 'none'})")
            topics = b"".join(_text(name) + b"\x00" for name in self.filters)
            link.sendall(packet(0x82, b"\x00\x01" + topics))
        elif kind == 9:  # SUBACK
            if len(body) < 3 or 0x80 in body[2:]:
                self.log("MQTT: the broker refuses a subscription: check what this account may read")
            self.subscribed.set()
        elif kind == 3:  # PUBLISH
            qos = (first >> 1) & 3
            size = int.from_bytes(body[:2], "big")
            start = 2 + size + (2 if qos else 0)
            if qos > 1 or len(body) < start:
                raise ValueError("the broker sent a malformed message")
            if qos:
                link.sendall(packet(0x40, body[2 + size:start]))
            topic = body[2:2 + size].decode("utf-8", errors="replace")
            self.on_message(topic, body[start:], bool(first & 1))
