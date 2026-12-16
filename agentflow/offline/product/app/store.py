"""SQLite storage for links, clicks and request metrics."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from .codes import generate_code
from .metrics import summarize

MAX_CODE_ATTEMPTS = 8
METRIC_WINDOW = 10_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
  code TEXT PRIMARY KEY, url TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL
);
CREATE TABLE IF NOT EXISTS clicks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL, ts REAL NOT NULL,
  referrer TEXT NOT NULL, device TEXT NOT NULL, browser TEXT NOT NULL, visitor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS clicks_code ON clicks(code);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, route TEXT NOT NULL,
  status INTEGER NOT NULL, ms REAL NOT NULL
);
"""


class CodeTaken(Exception):
    pass


class Store:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = threading.RLock()
        with self._lock:
            if path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def create_link(
        self, url: str, alias: str | None = None, expires_in: float | None = None
    ) -> dict[str, Any]:
        now = time.time()
        expires_at = now + expires_in if expires_in else None
        with self._lock:
            if alias:
                return self._insert(alias, url, now, expires_at)
            for _ in range(MAX_CODE_ATTEMPTS):
                try:
                    return self._insert(generate_code(), url, now, expires_at)
                except CodeTaken:
                    continue
        raise RuntimeError("could not allocate a unique code")

    def _insert(self, code: str, url: str, now: float, expires_at: float | None) -> dict[str, Any]:
        try:
            self._db.execute(
                "INSERT INTO links(code, url, created_at, expires_at) VALUES (?,?,?,?)",
                (code, url, now, expires_at),
            )
        except sqlite3.IntegrityError as exc:
            raise CodeTaken(code) from exc
        return {"code": code, "url": url, "expires_at": expires_at}

    def get_link(self, code: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT code, url, created_at, expires_at FROM links WHERE code=?", (code,)
            ).fetchone()
        if row is None:
            return None
        return {"code": row[0], "url": row[1], "created_at": row[2], "expires_at": row[3]}

    def record_click(
        self, code: str, referrer: str, device: str, browser: str, visitor: str
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO clicks(code, ts, referrer, device, browser, visitor)"
                " VALUES (?,?,?,?,?,?)",
                (code, time.time(), referrer, device, browser, visitor),
            )

    def record_request(self, route: str, status: int, ms: float) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO requests(ts, route, status, ms) VALUES (?,?,?,?)",
                (time.time(), route, status, ms),
            )

    def link_stats(self, code: str) -> dict[str, Any] | None:
        if self.get_link(code) is None:
            return None
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, referrer, device, browser, visitor FROM clicks WHERE code=?", (code,)
            ).fetchall()
        by_day = Counter(datetime.fromtimestamp(r[0], UTC).strftime("%Y-%m-%d") for r in rows)
        return {
            "code": code,
            "total_clicks": len(rows),
            "unique_visitors": len({r[4] for r in rows}),
            "clicks_by_day": dict(sorted(by_day.items())),
            "referrers": dict(Counter(r[1] for r in rows).most_common(10)),
            "devices": dict(Counter(r[2] for r in rows)),
            "browsers": dict(Counter(r[3] for r in rows)),
        }

    def platform_metrics(self) -> dict[str, Any]:
        with self._lock:
            links = self._db.execute("SELECT COUNT(*) FROM links").fetchone()[0]
            clicks = self._db.execute("SELECT COUNT(*) FROM clicks").fetchone()[0]
            visitors = self._db.execute("SELECT COUNT(DISTINCT visitor) FROM clicks").fetchone()[0]
            recent = self._db.execute(
                "SELECT status, ms FROM requests ORDER BY id DESC LIMIT ?", (METRIC_WINDOW,)
            ).fetchall()
        total = len(recent)
        server_errors = sum(1 for s, _ in recent if s >= 500)
        client_errors = sum(1 for s, _ in recent if 400 <= s < 500)
        return {
            "links": links,
            "clicks": clicks,
            "unique_visitors": visitors,
            "window_requests": total,
            "success_rate": (total - server_errors) / total if total else None,
            "failure_rate": server_errors / total if total else None,
            "client_error_rate": client_errors / total if total else None,
            "latency_ms": summarize([ms for _, ms in recent]),
        }
