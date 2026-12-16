"""Latency percentiles (nearest-rank; p100 is the maximum)."""

from __future__ import annotations

import math


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    if not 0 < p <= 100:
        raise ValueError("p must be in (0, 100]")
    ordered = sorted(values)
    rank = math.ceil(p / 100 * len(ordered))
    return ordered[rank - 1]


def summarize(latencies_ms: list[float]) -> dict[str, float | None]:
    return {f"p{p}": percentile(latencies_ms, p) for p in (50, 90, 99, 100)}
