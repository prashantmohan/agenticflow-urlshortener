"""Build the version 2 product tree (baseline plus overlay) for tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import agentflow.offline as offline

BASELINE = Path(offline.__file__).parent / "product"
OVERLAY = Path(offline.__file__).parent / "brownfield" / "product"
_IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", ".ruff_cache", "*.pyc", "*.db*")


PORTAL = Path(offline.__file__).parent / "ambiguous" / "product"


def merged_tree(dest: Path, *, portal: bool = False) -> Path:
    """Baseline plus the brownfield overlay; with portal=True also the M2 accounts and web app."""
    shutil.copytree(BASELINE, dest, ignore=_IGNORE, dirs_exist_ok=True)
    shutil.copytree(OVERLAY, dest, ignore=_IGNORE, dirs_exist_ok=True)
    if portal:
        shutil.copytree(PORTAL, dest, ignore=_IGNORE, dirs_exist_ok=True)
    return dest
