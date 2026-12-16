"""Per-minute operator report built from request records (ts, route, status, ms)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any

from .metrics import summarize


def build_report(
    rows: list[tuple[float, str, int, float]], *, minutes: int, now: float
) -> dict[str, Any]:
    cutoff = now - minutes * 60
    buckets: dict[int, list[tuple[str, int, float]]] = defaultdict(list)
    for ts, route, status, ms in rows:
        if ts >= cutoff:
            buckets[int(ts // 60)].append((route, status, ms))
    series = []
    for minute in sorted(buckets):
        items = buckets[minute]
        total = len(items)
        server_errors = sum(1 for _, s, _ in items if s >= 500)
        client_errors = sum(1 for _, s, _ in items if 400 <= s < 500)
        series.append(
            {
                "minute": datetime.fromtimestamp(minute * 60, UTC).strftime("%Y-%m-%dT%H:%MZ"),
                "requests": total,
                "server_errors": server_errors,
                "client_errors": client_errors,
                "success_rate": (total - server_errors) / total,
                "failure_rate": server_errors / total,
                **summarize([ms for _, _, ms in items]),
            }
        )
    everything = [r for items in buckets.values() for r in items]
    return {
        "window_minutes": minutes,
        "series": series,
        "total_requests": len(everything),
        "by_route": dict(Counter(route for route, _, _ in everything).most_common(10)),
        "latency_ms": summarize([ms for _, _, ms in everything]),
    }
