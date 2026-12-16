"""T108 to T110, T113 / OR-107 to OR-113, OR-115, OR-117: the version 2 product.

The baseline tree plus the overlay is written to a temp folder and its whole test suite is run
once. The baseline's own tests are part of that run, unchanged (OR-115).
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from agentflow.agents.tester import security_scan
from tests.helpers_product import BASELINE, OVERLAY, merged_tree

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def tree(tmp_path_factory) -> Path:
    return merged_tree(tmp_path_factory.mktemp("v2"))


@pytest.fixture(scope="module")
def suite(tree: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=tree, capture_output=True, text=True, timeout=600,
    )  # fmt: skip


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_whole_version_two_suite_passes(suite):
    assert suite.returncode == 0, suite.stdout[-2000:]
    assert int(re.search(r"(\d+) passed", suite.stdout).group(1)) > 150


def test_baseline_test_files_are_unchanged_in_the_merged_tree(tree):
    """The overlay may add tests but must not edit or remove a baseline test (OR-115)."""
    changed = []
    for base in sorted((BASELINE / "tests").glob("test_*.py")):
        if (OVERLAY / "tests" / base.name).exists():
            changed.append(base.name)
        elif digest(tree / "tests" / base.name) != digest(base):
            changed.append(base.name)
    assert changed == []


def test_the_migration_is_additive_only():
    sql = (OVERLAY / "migrations" / "001_add_title.sql").read_text().upper()
    assert "ADD COLUMN" in sql
    assert not re.search(r"\b(DROP|DELETE|TRUNCATE)\b", sql)


def test_the_overlay_passes_the_security_scan(tree):
    assert security_scan(tree) == []


def test_custom_names_migration_and_tier_d_files_exist(tree):
    for rel in ("migrations/001_add_title.sql", "app/migrate.py", "app/shard.py", "app/cache.py",
                "app/clickpipe.py", "app/rollup.py", "app/store.py", "scaleout.py"):  # fmt: skip
        assert (tree / rel).exists(), rel
