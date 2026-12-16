"""Ordered, idempotent SQL migrations: migrations/NNN_name.sql, applied once each.

Each file is a list of simple statements separated by semicolons (no semicolons inside string
literals). All statements of one file run in one transaction, and concurrent replicas are
serialized with BEGIN IMMEDIATE, so two processes starting together cannot both apply a file.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from pathlib import Path

NAME = re.compile(r"^\d{3}_[a-z0-9_]+\.sql$")


def migrations_dir() -> Path:
    env = os.environ.get("MIGRATIONS_DIR")
    return Path(env) if env else Path(__file__).resolve().parent.parent / "migrations"


def _statements(sql: str) -> list[str]:
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def apply_migrations(db: sqlite3.Connection, directory: Path | None = None) -> list[str]:
    """Apply pending migrations in name order. Returns the names applied by this call."""
    directory = directory or migrations_dir()
    db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at REAL)"
    )
    if not directory.is_dir():
        return []
    applied: list[str] = []
    for path in sorted(p for p in directory.iterdir() if NAME.match(p.name)):
        db.execute("BEGIN IMMEDIATE")
        try:
            done = db.execute("SELECT 1 FROM schema_migrations WHERE name=?", (path.name,))
            if done.fetchone() is None:
                for stmt in _statements(path.read_text(encoding="utf-8")):
                    db.execute(stmt)
                db.execute(
                    "INSERT INTO schema_migrations(name, applied_at) VALUES (?,?)",
                    (path.name, time.time()),
                )
                applied.append(path.name)
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
    return applied
