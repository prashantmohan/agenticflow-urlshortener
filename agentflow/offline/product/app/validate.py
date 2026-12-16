"""Input validation for values that come from outside. Strict on purpose: when in doubt, reject.

A destination URL ends up in a `Location` header, so anything that could split a header,
confuse a parser or smuggle credentials is refused before it is stored.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

MAX_URL = 2048

_PRINTABLE_ASCII = re.compile(r"^[\x21-\x7e]+$")  # no space, control or non-ASCII character
_FORBIDDEN = re.compile(r"[\\<>\"{}|^`]")  # not allowed unencoded in a URL (RFC 3986)
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_HOST_HEADER = re.compile(r"^(?:[A-Za-z0-9.-]{1,253}|\[[0-9A-Fa-f:]{2,45}\])(?::\d{1,5})?$")


def _host_error(host: str) -> str | None:
    if ":" in host:  # IPv6 literal (urlsplit strips the brackets)
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            return "invalid IPv6 address"
        return None
    if re.fullmatch(r"[0-9.]+", host):
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return "invalid IPv4 address"
        return None
    labels = host.split(".")
    if len(host) > 253 or not all(_LABEL.match(label) for label in labels):
        return "invalid host name"
    if labels[-1].isdigit():
        return "invalid host name"
    return None


def url_error(url: object) -> str | None:
    """Return why a destination URL is refused, or None when it is acceptable."""
    if not isinstance(url, str):
        return "url must be text"
    if not url or len(url) > MAX_URL:
        return f"url must be 1 to {MAX_URL} characters"
    if not _PRINTABLE_ASCII.match(url):
        return "url may contain only printable ASCII, with no spaces or control characters"
    if _FORBIDDEN.search(url):
        return "url contains characters that must be percent-encoded"
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return "url is not valid"
    if parts.scheme.lower() not in ("http", "https") or not url.lower().startswith(
        parts.scheme.lower() + "://"
    ):
        return "url must start with http:// or https://"
    if "@" in parts.netloc:
        return "credentials in a url are not allowed"
    if not host:
        return "url needs a host"
    if port is not None and not 1 <= port <= 65535:
        return "url has an invalid port"
    return _host_error(host)


def valid_url(url: object) -> bool:
    return url_error(url) is None


def safe_host_header(value: str | None) -> str:
    """A Host header is attacker-controlled; echo it back only if it looks like a host."""
    return value if value and _HOST_HEADER.match(value) else "localhost"
