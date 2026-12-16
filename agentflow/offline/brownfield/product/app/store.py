"""SQLite storage: links partitioned by code, optional readers, cache, separate analytics store.

Defaults behave like version 1 (one database, synchronous clicks). Everything new is opt-in:
`shards`, `analytics_path`, `async_clicks`, `read_replicas`.
"""

from __future__ import annotations

import sqlite3
import threading
import time
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from .cache import TTLCache
from .clickpipe import ClickPipeline, Row
from .codes import RESERVED, generate_code, valid_alias
from .metrics import summarize
from .migrate import apply_migrations
from .rollup import build_report
from .shard import shard_for, shard_path

MAX_CODE_ATTEMPTS = 8
METRIC_WINDOW = 10_000
MAX_TITLE = 100

LINKS_SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
  code TEXT PRIMARY KEY, url TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL
);
"""
ANALYTICS_SCHEMA = """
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
LINK_COLUMNS = "code, url, created_at, expires_at, title"


class CodeTaken(Exception):
    pass


class InvalidTitle(ValueError):
    pass


def _connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
    if path != ":memory:":
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA busy_timeout=10000")
    return db


def _link(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "code": row[0],
        "url": row[1],
        "created_at": row[2],
        "expires_at": row[3],
        "title": row[4],
    }


class _Reader:
    """A read-only connection to a shard file. Reads never take the primary's lock."""

    def __init__(self, path: str):
        self._db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self._lock = threading.Lock()

    def get(self, code: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                f"SELECT {LINK_COLUMNS} FROM links WHERE code=?", (code,)
            ).fetchone()
        return _link(row) if row else None

    def close(self) -> None:
        self._db.close()


class _Shard:
    def __init__(self, path: str, replicas: int):
        self.path = path
        self.db = _connect(path)
        self.lock = threading.RLock()
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(LINKS_SCHEMA)
        self.migrations = apply_migrations(self.db)
        self.readers: list[Any] = (
            [_Reader(path) for _ in range(replicas)] if path != ":memory:" else []
        )
        self._next = 0

    def get(self, code: str) -> dict[str, Any] | None:
        """Read from a reader if there is one; a miss or an error falls back to the primary."""
        if self.readers:
            self._next = (self._next + 1) % len(self.readers)
            try:
                found = self.readers[self._next].get(code)
            except Exception:  # noqa: BLE001 - a broken reader must not break reads
                found = None
            if found is not None:
                return found
        with self.lock:
            row = self.db.execute(
                f"SELECT {LINK_COLUMNS} FROM links WHERE code=?", (code,)
            ).fetchone()
        return _link(row) if row else None


class Store:
    def __init__(
        self,
        path: str = ":memory:",
        *,
        shards: int = 1,
        analytics_path: str | None = None,
        async_clicks: bool = False,
        read_replicas: int = 0,
        cache_size: int = 10_000,
        cache_ttl: float = 30.0,
    ):
        if shards < 1:
            raise ValueError("shards must be at least 1")
        self._shards = [_Shard(shard_path(path, i), read_replicas) for i in range(shards)]
        self._db = self._shards[0].db  # the primary connection (kept for v1 callers and tests)
        self._lock = self._shards[0].lock
        if analytics_path:
            self._adb = _connect(analytics_path)
            self._alock: threading.RLock = threading.RLock()
        else:
            self._adb, self._alock = self._db, self._lock
        with self._alock:
            self._adb.executescript(ANALYTICS_SCHEMA)
        self.cache = TTLCache(cache_size, cache_ttl)
        self.pipeline = ClickPipeline(self._write_rows, asynchronous=async_clicks)

    # ---- plumbing ---------------------------------------------------------------------
    def _shard(self, code: str) -> _Shard:
        return self._shards[shard_for(code, len(self._shards))]

    def _write_rows(self, rows: list[Row]) -> None:
        clicks = [v for kind, v in rows if kind == "click"]
        requests = [v for kind, v in rows if kind == "request"]
        with self._alock:
            self._adb.execute("BEGIN")
            try:
                self._adb.executemany(
                    "INSERT INTO clicks(code, ts, referrer, device, browser, visitor)"
                    " VALUES (?,?,?,?,?,?)",
                    clicks,
                )
                self._adb.executemany(
                    "INSERT INTO requests(ts, route, status, ms) VALUES (?,?,?,?)", requests
                )
                self._adb.execute("COMMIT")
            except Exception:
                self._adb.execute("ROLLBACK")
                raise

    def flush(self) -> None:
        self.pipeline.flush()

    def close(self) -> None:
        self.pipeline.close()
        for shard in self._shards:
            for reader in shard.readers:
                reader.close()
            with shard.lock:
                shard.db.close()
        if self._adb is not self._db:
            with self._alock:
                self._adb.close()

    # ---- links ------------------------------------------------------------------------
    def create_link(
        self,
        url: str,
        alias: str | None = None,
        expires_in: float | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        title = self._clean_title(title)
        now = time.time()
        expires_at = now + expires_in if expires_in else None
        if alias:
            return self._insert(alias, url, now, expires_at, title)
        for _ in range(MAX_CODE_ATTEMPTS):
            try:
                return self._insert(generate_code(), url, now, expires_at, title)
            except CodeTaken:
                continue
        raise RuntimeError("could not allocate a unique code")

    @staticmethod
    def _clean_title(title: str | None) -> str | None:
        if title is None:
            return None
        if any(unicodedata.category(ch) == "Cc" and not ch.isspace() for ch in title):
            raise InvalidTitle("title must not contain control characters")
        cleaned = " ".join(title.split())
        if len(cleaned) > MAX_TITLE:
            raise InvalidTitle(f"title must be at most {MAX_TITLE} characters")
        return cleaned or None

    def _insert(
        self, code: str, url: str, now: float, expires_at: float | None, title: str | None
    ) -> dict[str, Any]:
        shard = self._shard(code)
        try:
            with shard.lock:
                shard.db.execute(
                    "INSERT INTO links(code, url, created_at, expires_at, title)"
                    " VALUES (?,?,?,?,?)",
                    (code, url, now, expires_at, title),
                )
        except sqlite3.IntegrityError as exc:
            raise CodeTaken(code) from exc
        link = {
            "code": code, "url": url, "created_at": now, "expires_at": expires_at, "title": title
        }
        self.cache.set(code, link)
        return link

    def get_link(self, code: str) -> dict[str, Any] | None:
        cached = self.cache.get(code)
        if cached is not None:
            return dict(cached)
        link = self._shard(code).get(code)
        if link is not None:
            self.cache.set(code, link)
        return link  # misses are not cached, so a link made on another replica is found

    def alias_status(self, alias: str) -> dict[str, Any]:
        if alias.lower() in RESERVED:
            return {"alias": alias, "available": False, "reason": "reserved"}
        if not valid_alias(alias):
            return {"alias": alias, "available": False, "reason": "invalid"}
        taken = self._shard(alias).get(alias) is not None
        return {"alias": alias, "available": not taken, "reason": "taken" if taken else "free"}

    def list_links(self, limit: int = 20) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for shard in self._shards:
            with shard.lock:
                rows = shard.db.execute(
                    f"SELECT {LINK_COLUMNS} FROM links ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            found += [_link(r) for r in rows]
        found.sort(key=lambda link: link["created_at"], reverse=True)
        return found[:limit]

    # ---- analytics --------------------------------------------------------------------
    def record_click(
        self, code: str, referrer: str, device: str, browser: str, visitor: str
    ) -> None:
        self.pipeline.submit(("click", (code, time.time(), referrer, device, browser, visitor)))

    def record_request(self, route: str, status: int, ms: float) -> None:
        self.pipeline.submit(("request", (time.time(), route, status, ms)))

    def link_stats(self, code: str) -> dict[str, Any] | None:
        if self.get_link(code) is None:
            return None
        self.flush()  # a click that just happened must be counted
        with self._alock:
            rows = self._adb.execute(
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
        self.flush()
        links = 0
        for shard in self._shards:
            with shard.lock:
                links += shard.db.execute("SELECT COUNT(*) FROM links").fetchone()[0]
        with self._alock:
            clicks = self._adb.execute("SELECT COUNT(*) FROM clicks").fetchone()[0]
            visitors = self._adb.execute("SELECT COUNT(DISTINCT visitor) FROM clicks").fetchone()[0]
            recent = self._adb.execute(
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

    def operator_report(self, minutes: int = 60) -> dict[str, Any]:
        self.flush()
        now = time.time()
        with self._alock:
            rows = self._adb.execute(
                "SELECT ts, route, status, ms FROM requests WHERE ts >= ?", (now - minutes * 60,)
            ).fetchall()
        report = build_report(rows, minutes=minutes, now=now)
        report["cache"] = self.cache.stats()
        report["click_pipeline"] = self.pipeline.stats()
        report["storage"] = {
            "shards": len(self._shards),
            "read_replicas_per_shard": len(self._shards[0].readers),
            "separate_analytics_store": self._adb is not self._db,
            "migrations_applied_at_start": sorted({m for s in self._shards for m in s.migrations}),
        }
        return report
