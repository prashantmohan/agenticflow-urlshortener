"""T111 / OR-114: the scale-out experiment runs and reports honestly (product-level tests)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.helpers_product import merged_tree

pytestmark = pytest.mark.slow


def test_the_experiment_script_and_its_tests_pass(tmp_path):
    tree = merged_tree(tmp_path)
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_scaleout.py"],
        cwd=tree, capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    assert out.returncode == 0, out.stdout[-2000:]
