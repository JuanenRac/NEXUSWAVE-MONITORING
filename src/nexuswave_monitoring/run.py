"""NEXUSWAVE-MONITORING - the serve and report commands.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from nexuswave_monitoring.link import ServerLink
from nexuswave_monitoring.service import CONFIG_FILE, MonitorService, load_service_config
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


def serve(args: argparse.Namespace, service: MonitorService, lines: Iterable[str]) -> int:
    ingest = os.environ.get("NEXUSWAVE_INGEST_TOKEN")
    if not args.dry_run and not ingest:
        print("set NEXUSWAVE_INGEST_TOKEN to the ingest token of the server, or use --dry-run", file=sys.stderr)
        return 2
    link = ServerLink(args.server, ingest, os.environ.get("NEXUSWAVE_READ_TOKEN"))
    deliver: Callable[[dict[str, Any]], bool | None] = link.deliver
    if args.dry_run:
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
            service.seed(active, time.time())
            seeded = True

    seed()
    store = None if args.events is None else EventStore(args.events)
    received: queue.Queue[str | None] = queue.Queue(maxsize=1000)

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
    ended = False
    next_poll = 0.0
    try:
        while not ended:
            seed()
            try:
                line = received.get(timeout=1.0)
                if line is None:
                    ended = not args.chain
                elif line.strip():
                    service.telemetry(parse_line(line), time.time())
            except queue.Empty:
                pass
            if args.chain and time.time() >= next_poll:
                next_poll = time.time() + 1.0
                service.chain(link.chain(), time.time())
            service.tick(time.time())
            for event in service.events:
                print(f"{event.kind} {event.metric} on {event.node_id}", file=sys.stderr, flush=True)
                if store is not None:
                    store.append(event, time.time())
            service.events.clear()
            flush(service, deliver, lambda text: print(text, file=sys.stderr))
    except KeyboardInterrupt:
        pass
    finally:
        if args.report is not None:
            Path(args.report).write_text(json.dumps(service.report.as_dict(), indent=2) + "\n", encoding="utf-8")
    if service.pending:
        print(f"{len(service.pending)} alarm messages were not delivered", file=sys.stderr)
        return 1
    return 1 if unreadable else 0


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
    offline = commands.add_parser("report", help="report on recorded node messages, one JSON object per line")
    offline.add_argument("file", type=Path)
    for command in (live, offline):
        command.add_argument("--config", type=Path, default=CONFIG_FILE)
    args = parser.parse_args(argv)
    service = MonitorService(load_service_config(args.config), getattr(args, "simulated", False))
    if args.command == "report":
        with args.file.open(encoding="utf-8", errors="replace") as stream:
            print(json.dumps(report(stream, service), indent=2))
        return 0
    return serve(args, service, sys.stdin)
