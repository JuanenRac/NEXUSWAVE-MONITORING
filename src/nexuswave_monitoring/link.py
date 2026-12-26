"""NEXUSWAVE-MONITORING - the calls to NEXUSWAVE-SERVER, over its HTTP contract.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import http.client
import json
import sys
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

TIMEOUT_S = 5.0
REPORT_TIMEOUT_S = 90.0  # the server answers after the mail and the chats were tried


class ServerLink:
    def __init__(self, url: str, ingest_token: str | None, read_token: str | None = None) -> None:
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("the server address starts with http:// or https://")
        self.url = url.rstrip("/")
        self.ingest_token = ingest_token
        self.read_token = read_token

    def _call(self, path: str, token: str | None, body: dict[str, Any] | None = None, timeout: float = TIMEOUT_S) -> Any:
        headers = {"authorization": f"Bearer {token}"} if token else {}
        data = None
        if body is not None:
            headers["content-type"] = "application/json"
            data = json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:  # the scheme was checked
            return json.load(response)

    def deliver(self, message: dict[str, Any]) -> bool | None:
        """True: taken. False: refused for good (400). None: not delivered, to be tried again."""
        try:
            self._call("/api/v1/messages", self.ingest_token, message)
        except urllib.error.HTTPError as error:
            error.close()
            return False if error.code == 400 else None
        except (OSError, ValueError, http.client.HTTPException):
            return None
        return True

    def report(self, body: dict[str, Any]) -> dict[str, Any] | None:
        """Offers a scheduled report to the server, which sends it by the channels that are set up there.

        The answer of the server; empty when it has no channels (an older one); None when it could not be asked."""
        try:
            answer = self._call("/api/v1/notices/report", self.ingest_token, body, REPORT_TIMEOUT_S)
        except urllib.error.HTTPError as error:
            error.close()
            return {} if error.code == 404 else None
        except (OSError, ValueError, http.client.HTTPException):
            return None
        return answer if isinstance(answer, dict) else None

    def alarms(self) -> list[Any] | None:
        """The active alarms of the server.

        None: it cannot be asked now, try again later. Empty as well when it refuses the token: that does not change
        by asking again."""
        try:
            answer = self._call("/api/v1/alarms", self.read_token)
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in (401, 403):
                return None
            print("the server refuses to show its alarms: set NEXUSWAVE_READ_TOKEN", file=sys.stderr, flush=True)
            return []
        except (OSError, ValueError, http.client.HTTPException):
            return None
        return answer.get("active", []) if isinstance(answer, dict) else []

    def chain(self) -> Any:
        try:
            return self._call("/api/v1/chain", self.read_token)
        except (OSError, ValueError, http.client.HTTPException):
            return None
