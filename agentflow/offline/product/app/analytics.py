"""Click classification. No raw IP address is ever stored: visitors are a daily-rotating hash."""

from __future__ import annotations

import hashlib
from urllib.parse import urlparse


def device_of(user_agent: str) -> str:
    ua = user_agent.lower()
    if any(k in ua for k in ("bot", "spider", "crawl")):
        return "bot"
    if "ipad" in ua or "tablet" in ua:
        return "tablet"
    if any(k in ua for k in ("mobile", "iphone", "android")):
        return "mobile"
    return "desktop"


def browser_of(user_agent: str) -> str:
    ua = user_agent.lower()
    for needle, name in (
        ("edg/", "Edge"),
        ("opr/", "Opera"),
        ("firefox", "Firefox"),
        ("chrome", "Chrome"),
        ("safari", "Safari"),
        ("curl", "curl"),
    ):
        if needle in ua:
            return name
    return "Other"


def referrer_host(referrer: str) -> str:
    if not referrer:
        return "direct"
    return urlparse(referrer).netloc or "direct"


def visitor_hash(ip: str, user_agent: str, day: str, secret: str) -> str:
    """Same visitor, same day, same hash. The next day the hash changes."""
    raw = f"{secret}|{day}|{ip}|{user_agent}".encode()
    return hashlib.sha256(raw).hexdigest()[:16]
