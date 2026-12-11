"""Durable, size-bounded SQLite event queue."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any
from functools import wraps

MAX_BYTES = 10_000_000
PAGE_SIZE = 4096


def synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class QueueStore:
    def __init__(self, path: str | Path, collector_id: str | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute(f"PRAGMA max_page_count={MAX_BYTES // PAGE_SIZE}")
        self.db.execute("""CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS events(
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            interval_id TEXT UNIQUE NOT NULL,
            payload TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending',
            reason TEXT NOT NULL DEFAULT '')""")
        row = self.db.execute("SELECT value FROM meta WHERE key='collector_id'").fetchone()
        self.collector_id = row[0] if row else (collector_id or str(uuid.uuid4()))
        self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('collector_id',?)", (self.collector_id,))
        self.db.commit()

    def _trim(self) -> None:
        # SQLite's page limit is a hard ceiling. Keep headroom for database metadata.
        while self.path.exists() and self.path.stat().st_size > MAX_BYTES - PAGE_SIZE:
            row = self.db.execute("SELECT seq FROM events ORDER BY seq LIMIT 1").fetchone()
            if not row:
                break
            self.db.execute("DELETE FROM events WHERE seq=?", row)
            self.db.commit()
        if self.path.exists() and self.path.stat().st_size > MAX_BYTES - PAGE_SIZE:
            self.db.execute("VACUUM")

    @synchronized
    def add(self, event: dict[str, Any]) -> None:
        data = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
        while True:
            try:
                self.db.execute("INSERT INTO events(interval_id,payload) VALUES(?,?)", (event["interval_id"], data))
                self.db.commit()
                self._trim()
                return
            except sqlite3.OperationalError as exc:
                self.db.rollback()
                if "full" not in str(exc).lower():
                    raise
                row = self.db.execute("SELECT seq FROM events ORDER BY seq LIMIT 1").fetchone()
                if row is None:
                    raise
                self.db.execute("DELETE FROM events WHERE seq=?", row)
                self.db.commit()

    @synchronized
    def pending(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT payload FROM events WHERE state='pending' ORDER BY seq LIMIT ?", (limit,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    @synchronized
    def all(self) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT seq,interval_id,payload,state,reason FROM events ORDER BY seq").fetchall()
        return [{"seq": r[0], "interval_id": r[1], "event": json.loads(r[2]), "state": r[3], "reason": r[4]} for r in rows]

    @synchronized
    def acknowledge(self, ids: list[str]) -> None:
        self.db.executemany("DELETE FROM events WHERE interval_id=?", [(item,) for item in ids])
        self.db.commit()

    @synchronized
    def reject(self, ids_and_reasons: dict[str, str]) -> None:
        rows = [(str(reason)[:1024], key) for key, reason in ids_and_reasons.items()]
        while True:
            try:
                self.db.executemany("UPDATE events SET state='rejected',reason=? WHERE interval_id=?", rows)
                self.db.commit()
                self._trim()
                return
            except sqlite3.OperationalError as exc:
                self.db.rollback()
                if "full" not in str(exc).lower():
                    raise
                oldest = self.db.execute("SELECT seq FROM events ORDER BY seq LIMIT 1").fetchone()
                if oldest is None:
                    return
                self.db.execute("DELETE FROM events WHERE seq=?", oldest)
                self.db.commit()

    @synchronized
    def clear(self) -> None:
        self.db.execute("DELETE FROM events")
        self.db.commit()

    @synchronized
    def clear_session(self) -> None:
        self.clear()

    @property
    @synchronized
    def bytes_on_disk(self) -> int:
        return self.path.stat().st_size if self.path.exists() else 0

    @synchronized
    def close(self) -> None:
        self.db.close()
