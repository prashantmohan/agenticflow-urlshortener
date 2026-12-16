"""T19 / OR-19, OR-21: the bundled reference product works when written out and tested."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agentflow.offline import OfflineProvider

pytestmark = pytest.mark.slow


def test_bundle_files_reproduce_a_product_whose_own_tests_pass(tmp_path: Path):
    prov = OfflineProvider()
    from agentflow.llm.base import LLMRequest

    for tid in prov.tasks:
        req = LLMRequest(
            stage="coder", model="m", system="s", prompt=f"TASK_ID: {tid}\n", max_output_tokens=1
        )
        for f in json.loads(prov.complete(req).text)["files"]:
            dest = tmp_path / f["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(f["content"], encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_product_file_is_covered_by_some_task():
    prov = OfflineProvider()
    covered = {p for t in prov.tasks.values() for p in t["file_scope"]}
    shipped = {
        str(p.relative_to(prov.product))
        for p in prov.product.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and ".pytest_cache" not in p.parts
        and ".ruff_cache" not in p.parts
        and p.suffix != ".pyc"
    }
    assert shipped == covered
