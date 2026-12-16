"""Glob matching and the scope guard (OR-10)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import PurePosixPath


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern[str]:
    out = ""
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile(out + r"\Z")


def match_glob(path: str, pattern: str) -> bool:
    return bool(_compile(pattern).match(path))


def _unsafe(path: str) -> str | None:
    if path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", path):
        return "absolute path"
    if ".." in PurePosixPath(path.replace("\\", "/")).parts:
        return "path traversal"
    return None


def check_scope(changed_paths: list[str], file_scope: list[str]) -> list[str]:
    """Return one message per violating path. An empty list means the change is in scope."""
    violations: list[str] = []
    for raw in changed_paths:
        problem = _unsafe(raw)
        if problem:
            violations.append(f"{raw}: {problem}")
            continue
        path = raw.replace("\\", "/").removeprefix("./")
        if not any(match_glob(path, g) for g in file_scope):
            violations.append(f"{raw}: outside the task's file scope")
    return violations
