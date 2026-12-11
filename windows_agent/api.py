"""Gaze HTTP API client (stdlib only)."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class ApiError(Exception):
    status: int
    body: dict[str, Any]

    @property
    def code(self) -> str:
        return str(self.body.get("code", ""))


class GazeApi:
    def __init__(self, base_url: str, timeout: float = 5):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None

    def _request(self, method: str, path: str, body: dict | None = None, timeout: float | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                detail = json.loads(raw) if raw else {}
            except ValueError:
                detail = {}
            raise ApiError(error.code, detail) from error

    def login(self, password: str, collector_id: str) -> str:
        _, result = self._request("POST", "/auth/sessions", {
            "password": password,
            "client_type": "windows_agent",
            "collector_id": collector_id,
        })
        self.token = result["session_token"]
        return result["session_id"]

    def send(self, events: list[dict[str, Any]], timeout: float | None = None) -> None:
        self._request("POST", "/activity-intervals/batch", {"events": events}, timeout=timeout)

    def logout(self, timeout: float = 3) -> bool:
        if not self.token:
            return True
        try:
            self._request("DELETE", "/auth/sessions/current", timeout=timeout)
            return True
        except ApiError as exc:
            return exc.status == 401 and exc.code == "session_invalid"
        except OSError:
            return False
        finally:
            self.token = None
