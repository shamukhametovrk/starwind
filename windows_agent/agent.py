"""Foreground activity segmentation, dispatch and session lifecycle."""
from __future__ import annotations

import uuid
import threading
from functools import wraps
from datetime import datetime, timezone

from .api import ApiError, GazeApi
from .platform_win import Clock, WindowsProbe
from .store import QueueStore


def synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Collector:
    def __init__(self, store: QueueStore, api: GazeApi, probe=None, clock=None):
        self.store, self.api = store, api
        self._lock = threading.RLock()
        self.probe = probe or WindowsProbe()
        self.clock = clock or Clock()
        self.allowed = False
        self.running = False
        self.status = "Разрешите сбор активности"
        self.current_id: str | None = None
        self.started: float | None = None
        self.last_tick: float | None = None
        self.last_wall: float | None = None
        self.system_suspended = False
        self.last_send = 0.0

    @synchronized
    def set_allowed(self, allowed: bool) -> None:
        self.allowed = allowed
        if not allowed:
            self._finish("permission_revoked")
            self.running = False
            self.status = "Разрешите сбор активности"
        else:
            self.status = "Ожидается подключение к системе" if not self.api.token else "Сбор активен"

    @synchronized
    def login(self, password: str) -> None:
        self.api.login(password, self.store.collector_id)
        self.status = "Сбор активен" if self.allowed else "Разрешите сбор активности"

    def _finish(self, reason: str, ended: float | None = None) -> None:
        if self.current_id is None or self.started is None:
            return
        end = ended if ended is not None else self.clock.now()
        cursor = self.started
        while end > cursor:
            boundary = min(end, cursor + 60)
            final_part = boundary == end
            self.store.add({
                "interval_id": self.current_id,
                "collector_id": self.store.collector_id,
                "source": "windows_agent",
                "target_type": "application",
                "target_id": self._target,
                "measurement_basis": "windows_foreground_process",
                "started_at": iso(cursor),
                "ended_at": iso(boundary),
                "end_reason": reason if final_part else "periodic_flush",
            })
            cursor = boundary
            if cursor < end:
                self.current_id = str(uuid.uuid4())
        self.current_id = None
        self.started = None

    def _start(self, target: str, now: float) -> None:
        self.current_id = str(uuid.uuid4())
        self.started = now
        self._target = target

    @synchronized
    def system_suspend(self) -> None:
        """Handle WM_POWERBROADCAST/PBT_APMSUSPEND before Windows sleeps."""
        self._finish("system_sleep", self.clock.now())
        self.system_suspended = True
        self.running = False
        self.status = "Устройство спит"

    @synchronized
    def system_resume(self) -> None:
        """Resume at the current foreground sample without filling the sleep gap."""
        self.system_suspended = False
        self.last_tick = self.clock.monotonic()
        self.last_wall = self.clock.now()
        self.running = False

    @synchronized
    def tick(self) -> None:
        now_mono = self.clock.monotonic()
        now = self.clock.now()
        if self.last_tick is not None and self.last_wall is not None:
            elapsed_wall = now - self.last_wall
            elapsed_mono = now_mono - self.last_tick
            if elapsed_wall - elapsed_mono > 5:
                self._finish("system_sleep", self.last_wall)
                self.current_id = self.started = None
        self.last_tick = now_mono
        self.last_wall = now
        if self.system_suspended:
            self.running = False
            self.status = "Устройство спит"
            return
        if not self.allowed or not self.api.token:
            self.running = False
            self.status = "Разрешите сбор активности" if not self.allowed else "Ожидается подключение к системе"
            return
        if self.probe.locked():
            self._finish("device_locked", now)
            self.running = False
            self.status = "Устройство заблокировано"
        else:
            active = self.probe.foreground()
            if active is None:
                self._finish("focus_lost", now)
                self.running = False
                self.status = "Ожидается активное приложение"
            else:
                self.running = True
                self.status = "Сбор активен"
                if self.current_id and active.target_id != self._target:
                    self._finish("target_changed", now)
                if self.current_id is None:
                    self._start(active.target_id[:255], now)
                elif now - self.started >= 60:
                    last_start = self.started
                    boundary = last_start + ((now - last_start) // 60) * 60
                    self._finish("periodic_flush", boundary)
                    self._start(active.target_id[:255], boundary)
        if now_mono - self.last_send >= 5:
            self.flush()
            self.last_send = now_mono

    @synchronized
    def flush(self) -> None:
        events = self.store.pending(500)
        if not events:
            return
        try:
            self.api.send(events)
            self.store.acknowledge([event["interval_id"] for event in events])
        except ApiError as exc:
            if exc.status == 401 and exc.code == "session_invalid":
                self.api.token = None
                self.store.clear_session()
                self.current_id = None
                self.started = None
                self.running = False
                self.status = "Ожидается подключение к системе"
            elif exc.status in (400, 422):
                errors = exc.body.get("event_errors", [])
                rejected = {}
                for item in errors:
                    index = item.get("index")
                    if isinstance(index, int) and 0 <= index < len(events):
                        rejected[events[index]["interval_id"]] = str(item.get("message", "Ошибка события"))[:1024]
                if not errors:
                    rejected = {event["interval_id"]: str(exc.body.get("message", "Ошибка пакета"))[:1024] for event in events}
                self.store.reject(rejected)
                # Retry all remaining valid events; rejected rows retain their queue position.
                if rejected and len(rejected) < len(events):
                    self.flush()
        except OSError:
            # Keep collecting and retain the same event IDs until connectivity returns.
            pass
        except Exception:
            # Timeouts and offline errors leave every pending ID and payload intact.
            return

    @synchronized
    def logout(self) -> bool:
        deadline = self.clock.monotonic() + 3.0
        self._finish("session_ended")
        self.running = False
        ok = False
        try:
            while self.api.token and self.clock.monotonic() < deadline:
                events = self.store.pending(500)
                if not events:
                    break
                try:
                    remaining = max(0.01, deadline - self.clock.monotonic())
                    self.api.send(events, timeout=remaining)
                    self.store.acknowledge([event["interval_id"] for event in events])
                except Exception:
                    break
            remaining = max(0.01, deadline - self.clock.monotonic())
            ok = self.api.logout(timeout=remaining)
        finally:
            self.store.clear_session()
            self.status = "Ожидается подключение к системе"
        return ok
