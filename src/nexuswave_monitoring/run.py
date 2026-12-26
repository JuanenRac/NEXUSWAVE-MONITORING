"""NEXUSWAVE-MONITORING - the serve and report commands.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import random
import sqlite3
import ssl
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from nexuswave_monitoring import demo, history, mqtt, web
from nexuswave_monitoring.link import ServerLink
from nexuswave_monitoring.service import CONFIG_FILE, MonitorService, load_service_config
from nexuswave_monitoring.station import Station
from nexuswave_monitoring.store import EventStore

MAX_LINE = 64 * 1024
SEED_EVERY_S = 5.0


def parse_line(line: str) -> Any:
    """The message of one line, or None."""
    if len(line) > MAX_LINE:
        return None
    try:
        return json.loads(line)
    except (ValueError, RecursionError):
        return None


def flush(service: MonitorService, deliver: Callable[[dict[str, Any]], bool | None], log: Callable[[str], None]) -> None:
    """Delivers what waits, oldest first, and stops at the first message that cannot be delivered now."""
    while service.pending:
        taken = deliver(service.pending[0])
        if taken is None:
            return
        message = service.pending.popleft()
        if not taken:
            log(f"the server refused an alarm message: {message['payload']}")


def report(lines: Iterable[str], service: MonitorService) -> dict[str, Any]:
    """Replays recorded messages, one JSON object per line, on their own timestamps."""
    for line in lines:
        if not line.strip():
            continue
        message = parse_line(line)
        stamp = message.get("timestamp_ms") if isinstance(message, dict) else None
        # A larger stamp than this cannot be a time, and a much larger one does not fit a float.
        if not isinstance(stamp, int) or isinstance(stamp, bool) or not 0 <= stamp < 2**63:
            service.rejected += 1
            continue
        service.tick(stamp / 1000)
        service.telemetry(message, stamp / 1000)
        service.pending.clear()
    return {**service.report.as_dict(), "rejected": service.rejected}


def from_broker(service: MonitorService, settings: mqtt.MqttSettings, topic: str, payload: bytes, retained: bool,
                now: float) -> None:
    """One message of the broker: a reading when it passes every check, counted as rejected otherwise."""
    if mqtt.CHAIN_TOPIC.fullmatch(topic):
        node = mqtt.chain_node_from(topic, payload, now * 1000)
        if node is not None:
            service.chain({"nodes": [node]}, now)
        elif payload:  # an empty one only clears what the broker had retained
            service.rejected += 1
        return
    # A retained reading is the past: it must not count as the node being alive.
    message = None if retained else mqtt.telemetry_from(topic, payload, settings.max_message_bytes)
    if message is None:
        service.rejected += 1
    else:
        service.telemetry(message, now)


def serve(args: argparse.Namespace, service: MonitorService, lines: Iterable[str],
          broker: mqtt.MqttSettings | None = None, password: str = "", station: Station | None = None,
          page: web.WebServer | None = None) -> int:
    lock = station.lock if station is not None else threading.RLock()
    demonstration = getattr(args, "demo", False)
    noise = random.Random(1) if demonstration else None
    ingest = os.environ.get("NEXUSWAVE_INGEST_TOKEN")
    if not args.dry_run and not ingest:
        print("set NEXUSWAVE_INGEST_TOKEN to the ingest token of the server, or use --dry-run", file=sys.stderr)
        return 2
    link = ServerLink(args.server, ingest, os.environ.get("NEXUSWAVE_READ_TOKEN"))
    deliver: Callable[[dict[str, Any]], bool | None] = link.deliver
    if demonstration:
        deliver = lambda message: True
    elif args.dry_run:
        deliver = lambda message: print(json.dumps(message), flush=True) is None  # noqa: E731

    # A server that does not answer yet (both started by a power cut, for example) is asked again until it does.
    seeded = args.dry_run
    next_seed = 0.0

    def seed() -> None:
        nonlocal seeded, next_seed
        if seeded or time.time() < next_seed:
            return
        next_seed = time.time() + SEED_EVERY_S
        active = link.alarms()
        if active is not None:
            with lock:
                service.seed(active, time.time())
            seeded = True

    def offer(item: dict[str, Any]) -> None:
        assert station is not None
        answer = link.report(item["body"])
        with lock:
            station.reports.sent(item["schedule"], item["date"], answer, time.time())

    seed()
    store = None if args.events is None else EventStore(args.events)
    # A line of the input, a message of the broker, or None when the input ends.
    received: queue.Queue[str | tuple[str, bytes, bool] | None] = queue.Queue(maxsize=1000)
    subscriber: mqtt.Subscriber | None = None
    if broker is not None:
        def take(topic: str, payload: bytes, retained: bool) -> None:
            try:
                received.put_nowait((topic, payload, retained))
            except queue.Full:  # a broker faster than this service: the newest is lost, the connection is kept
                service.rejected += 1

        # With --chain the chain is already read from the server: taking it here too would count the loss twice.
        filters = mqtt.TELEMETRY_FILTERS if args.chain else (*mqtt.TELEMETRY_FILTERS, mqtt.CHAIN_FILTER)
        subscriber = mqtt.Subscriber(broker, password, filters, take,
                                     lambda text: print(text, file=sys.stderr, flush=True))

    unreadable: list[str] = []

    def read() -> None:
        try:
            for line in lines:
                received.put(line)
        except (OSError, ValueError) as error:
            unreadable.append(str(error))
            print(f"the input cannot be read: {error}", file=sys.stderr, flush=True)
        finally:
            received.put(None)

    threading.Thread(target=read, daemon=True).start()
    listening = None if subscriber is None else threading.Thread(target=subscriber.run, daemon=True)
    if listening is not None:
        listening.start()
    ended = False
    next_poll = 0.0
    next_demo = 0.0
    try:
        while not ended:
            seed()
            try:
                line = received.get(timeout=1.0)
            except queue.Empty:
                line = ""
            # The server is asked without the lock: the web page does not wait for it.
            chain = None
            waiting: list[dict[str, Any]] = []
            if args.chain and time.time() >= next_poll:
                next_poll = time.time() + 1.0
                chain = link.chain()
            with lock:
                if line is None:
                    ended = not args.chain and broker is None and page is None and noise is None
                elif isinstance(line, tuple):
                    assert broker is not None
                    from_broker(service, broker, *line, time.time())
                elif line.strip():
                    service.telemetry(parse_line(line), time.time())
                if noise is not None and time.time() >= next_demo:
                    next_demo = time.time() + 2.0
                    for message in demo.messages(time.time(), time.time(), noise):
                        service.telemetry(message, time.time())
                if chain is not None:
                    service.chain(chain, time.time())
                service.tick(time.time())
                if station is not None:
                    station.run_schedules(time.time())
                    waiting = station.reports.take_outbox()
                events = list(service.events)
                service.events.clear()
                if station is not None:
                    station.keep(events, time.time())
            # Outside the lock and the loop: a slow mail server delays neither the alarms nor the web page.
            if not args.dry_run:
                for item in waiting:
                    threading.Thread(target=offer, args=(item,), daemon=True).start()
            for event in events:
                print(f"{event.kind} {event.metric} on {event.node_id}", file=sys.stderr, flush=True)
                if store is not None:
                    store.append(event, time.time())
            flush(service, deliver, lambda text: print(text, file=sys.stderr))
    except KeyboardInterrupt:
        pass
    finally:
        if subscriber is not None and listening is not None:
            subscriber.stop.set()
            listening.join(timeout=3)
        if page is not None:
            page.shutdown()
            page.server_close()
        if station is not None:
            station.close()
        if args.report is not None:
            Path(args.report).write_text(json.dumps(service.report.as_dict(), indent=2) + "\n", encoding="utf-8")
    if service.pending:
        print(f"{len(service.pending)} alarm messages were not delivered", file=sys.stderr)
        return 1
    return 1 if unreadable else 0


def broker_of(path: Path | None) -> tuple[mqtt.MqttSettings | None, str]:
    """The broker to read from and its password, or none. A wrong setting stops the start."""
    if path is None:
        named = os.environ.get("NEXUSWAVE_MQTT_CONFIG", "")
        if not named and not mqtt.CONFIG_FILE.is_file():  # an installed wheel carries no settings: off
            return None, ""
        path = Path(named) if named else mqtt.CONFIG_FILE
    settings = mqtt.load_mqtt_config(path)
    if not settings.enabled:
        return None, ""
    if settings.ca_file:
        ssl.create_default_context(cafile=settings.ca_file)  # a bad file is said now, not on every attempt
    return settings, mqtt.password_of(settings)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="nexuswave-monitoring")
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("serve", help="read node messages from standard input and send alarms to the server")
    live.add_argument("--server", default="http://127.0.0.1:18190")
    live.add_argument("--chain", action="store_true", help="also read GET /api/v1/chain every second")
    live.add_argument("--dry-run", action="store_true", help="print the alarm messages instead of sending them")
    live.add_argument("--events", type=Path, help="keep the changes of the alarms in this file")
    live.add_argument("--report", type=Path, help="write the report of the run to this file at the end")
    live.add_argument("--simulated", action="store_true", help="the readings are simulated: every alarm says so")
    live.add_argument("--mqtt-config", type=Path,
                      help="settings of the broker the nodes publish to; off unless the file turns it on")
    live.add_argument("--web", action="store_true", help="serve the web page, on the loopback unless the settings say otherwise")
    live.add_argument("--web-config", type=Path, help="settings of the web page; off unless the file or --web turns it on")
    live.add_argument("--data", type=Path, help="folder of the history and the changed settings (default: that of --events)")
    live.add_argument("--history-config", type=Path, default=history.CONFIG_FILE)
    live.add_argument("--demo", action="store_true",
                      help="made-up readings, to look at the web page: nothing is sent to a server or kept on disk")
    offline = commands.add_parser("report", help="report on recorded node messages, one JSON object per line")
    offline.add_argument("file", type=Path)
    for command in (live, offline):
        command.add_argument("--config", type=Path, default=CONFIG_FILE)
    args = parser.parse_args(argv)
    if args.command == "report":
        service = MonitorService(load_service_config(args.config))
        with args.file.open(encoding="utf-8", errors="replace") as stream:
            print(json.dumps(report(stream, service), indent=2))
        return 0
    if args.demo:
        if args.data is not None or args.events is not None or args.chain:
            parser.error("--demo keeps nothing and reads nothing: it does not go with --data, --events or --chain")
        args.dry_run = args.web = args.simulated = True
    try:
        broker, password = (None, "") if args.demo else broker_of(args.mqtt_config)
    except (OSError, ValueError) as error:
        print(f"MQTT settings: {error}", file=sys.stderr)
        return 2
    try:
        station, page = station_of(args)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"web page or history settings: {error}", file=sys.stderr)
        return 2
    if station is None:
        service = MonitorService(load_service_config(args.config), args.simulated)
    else:
        service = station.service
    lines: Iterable[str] = () if args.demo else sys.stdin
    return serve(args, service, lines, broker, password, station, page)


def station_of(args: argparse.Namespace) -> tuple[Station | None, web.WebServer | None]:
    """The history, the changeable settings and the web page, when any of them was asked for."""
    named = args.web_config or os.environ.get("NEXUSWAVE_MONITORING_WEB_CONFIG")
    settings = web.load_web_config(Path(named) if named else web.CONFIG_FILE)
    wanted = args.web or settings.enabled
    data = args.data or (None if args.events is None else args.events.parent)
    if args.demo:
        data = None
    elif data is None and not wanted:
        return None, None
    base = json.loads(args.config.read_text(encoding="utf-8"))
    station = Station(base, history.load_history_config(args.history_config), data, args.simulated)
    if args.demo:
        demo.fill(station, time.time(), random.Random(1))
        print("demo: every reading is made up and no message is sent", file=sys.stderr, flush=True)
    if not wanted:
        return station, None
    page = web.start(settings, station, server_url=getattr(args, "server", web.DEFAULT_SERVER), demo=args.demo)
    scheme = "https" if settings.cert_file else "http"
    host = f"[{settings.host}]" if ":" in settings.host else settings.host
    print(f"web page on {scheme}://{host}:{page.server_address[1]}/", file=sys.stderr, flush=True)
    return station, page
