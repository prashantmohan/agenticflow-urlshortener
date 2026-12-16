"""Append-only audit log with secret redaction (OR-09)."""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED]"),
    (re.compile(r"sk-ant-[0-9A-Za-z_\-]{10,}"), "[REDACTED]"),
    (re.compile(r"\bBearer\s+[0-9A-Za-z._\-]{16,}"), "Bearer [REDACTED]"),
    (
        re.compile(r"(?i)\b(api[_-]?key|secret|token|password)(\"?\s*[:=]\s*\"?)([^\s\",]+)"),
        r"\1\2[REDACTED]",
    ),
]


_STRICT_FROM = 3  # patterns before this index match real key formats; the rest are heuristics


def redact(value: Any, *, strict: bool = True) -> Any:
    """Recursively redact secrets from strings inside dicts and lists.

    `strict` adds the loose `secret: value` heuristics. Audit logs use it. Replay recordings do
    not: those heuristics rewrite ordinary code such as `secret: str`, which breaks replay.
    """
    if isinstance(value, str):
        for pattern, repl in _PATTERNS if strict else _PATTERNS[:_STRICT_FROM]:
            value = pattern.sub(repl, value)
        return value
    if isinstance(value, dict):
        return {k: redact(v, strict=strict) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, strict=strict) for v in value]
    return value


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


_LOCK = threading.Lock()  # one writer at a time, across threads


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def log(self, event: str, **fields: Any) -> None:
        record = {"ts": utcnow_iso(), "event": event, **fields}
        line = json.dumps(redact(record), sort_keys=False, default=str)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
        return out
