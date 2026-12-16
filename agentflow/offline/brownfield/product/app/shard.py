"""Stable shard choice keyed by the short code."""

from __future__ import annotations

import hashlib


def shard_for(code: str, shards: int) -> int:
    if shards < 1:
        raise ValueError("shards must be at least 1")
    return int(hashlib.sha1(code.encode()).hexdigest()[:8], 16) % shards


def shard_path(path: str, index: int) -> str:
    """Shard 0 keeps the original file name so a single-shard database is unchanged."""
    if path == ":memory:" or index == 0:
        return path
    stem, dot, ext = path.rpartition(".")
    return f"{stem}.shard{index}.{ext}" if dot else f"{path}.shard{index}"
