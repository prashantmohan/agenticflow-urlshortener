"""T205 / T206: the accounts, roles and web app overlay passes its own tests, and the baseline and
version 2 tests, when merged with the portal overlay."""

from __future__ import annotations

import re
import subprocess
import sys

import pytest

from tests.helpers_product import merged_tree

pytestmark = pytest.mark.slow


def test_portal_tree_passes_all_product_tests(tmp_path):
    tree = merged_tree(tmp_path / "p", portal=True)
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"],
        cwd=tree, capture_output=True, text=True, timeout=900,
    )  # fmt: skip
    assert res.returncode == 0, res.stdout[-3000:]
    assert re.search(r"\d+ passed", res.stdout)


def test_page_script_parses_with_node(tmp_path):
    import shutil

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    tree = merged_tree(tmp_path / "p", portal=True)
    src = (tree / "app" / "ui.py").read_text(encoding="utf-8")
    js = re.search(r'SCRIPT = r"""(.*?)"""', src, re.S).group(1)
    (tmp_path / "ui.js").write_text(js, encoding="utf-8")
    res = subprocess.run([node, "--check", str(tmp_path / "ui.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
