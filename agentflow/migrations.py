"""Migration helpers for gate summaries (OR-104)."""

from __future__ import annotations

import re

_DESTRUCTIVE = [
    (re.compile(r"\bDROP\s+(TABLE|COLUMN|INDEX|VIEW|TRIGGER)\b", re.I), "DROP"),
    (re.compile(r"\bDELETE\s+FROM\b", re.I), "DELETE"),
    (re.compile(r"\bTRUNCATE\b", re.I), "TRUNCATE"),
    (re.compile(r"\bALTER\s+TABLE\b[^;]*\bDROP\b", re.I), "ALTER ... DROP"),
    (re.compile(r"\bUPDATE\b[^;]*\bSET\b(?![^;]*\bWHERE\b)", re.I), "UPDATE without WHERE"),
]


def is_migration_path(path: str) -> bool:
    p = path.replace("\\", "/")
    return p.endswith(".sql") or p.startswith("migrations/") or "/migrations/" in p


def destructive_statements(sql: str) -> list[str]:
    """Names of destructive operations found in `sql` (comments are ignored)."""
    code = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
    found: list[str] = []
    for pattern, label in _DESTRUCTIVE:
        if pattern.search(code) and label not in found:
            found.append(label)
    return found


def migration_summary(files: dict[str, str]) -> str:
    """One line for a gate: which migration files, and whether any are destructive."""
    parts = []
    for path, sql in sorted(files.items()):
        bad = destructive_statements(sql)
        parts.append(f"{path} [DESTRUCTIVE: {', '.join(bad)}]" if bad else f"{path} [additive]")
    return "migration files: " + "; ".join(parts)
