"""Short code generation and validation."""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
CODE_LENGTH = 7
_ALIAS = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
RESERVED = {"api", "healthz", "static", "admin"}


def generate_code(length: int = CODE_LENGTH) -> str:
    """A random base62 code. Random, not sequential, so links cannot be enumerated."""
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def valid_alias(alias: str) -> bool:
    return bool(_ALIAS.match(alias)) and alias.lower() not in RESERVED
