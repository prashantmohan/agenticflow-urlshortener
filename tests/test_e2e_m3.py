"""T305 / M3 exit test on a real offline brownfield run: B2 and B3 run in parallel, an aborted run
rolls back to the baseline and keeps its work as evidence, and the aggregate report counts it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from agentflow.cli import main

pytestmark = pytest.mark.slow
ROOT = Path(__file__).parent.parent
CACHE = {"__pycache__", ".pytest_cache", ".ruff_cache"}


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for name in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "AGENTFLOW_PROVIDER"):
        monkeypatch.delenv(name, raising=False)


def cli(*args: str):
    return CliRunner().invoke(main, list(args))


def files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and not (CACHE & set(p.parts)) and p.suffix != ".pyc" and ".db" not in p.name
    }


def test_parallel_build_then_abort_rolls_back_and_is_reported(tmp_path):
    runs = tmp_path / "runs"
    base = ["--runs-dir", str(runs), "--provider", "offline"]
    res = cli("run", str(ROOT / "scenarios/brownfield.md"), "--scenario", "brownfield",
              "--no-prompt", "--run-id", "b1", *base)  # fmt: skip
    assert "paused" in res.output, res.output  # the migration gate (B1)
    run = runs / "b1"
    assert (
        cli("approve", "b1-apr-0001", "--decision", "approve", "--runs-dir", str(runs)).exit_code
        == 0
    )
    res = cli("resume", "b1", *base)
    assert "deploy_gate" in res.output, res.output

    # 1. B2 and B3 are independent: they ran as one parallel group, joined, then B4 followed
    audit = [json.loads(x) for x in (run / "audit.jsonl").read_text().splitlines()]
    joined = [e for e in audit if e["event"] == "parallel_group_joined"]
    assert len(joined) == 1 and joined[0]["tasks"] == ["B2", "B3"]
    assert joined[0]["applied"] == ["B2", "B3"] and joined[0]["failed"] == []
    applied = [e["task_id"] for e in audit if e["event"] == "task_applied"]
    assert applied == ["B1", "B2", "B3", "B4", "B5"]
    assert (run / "workspace" / "app" / "shard.py").exists()

    # 2. the human aborts at the deploy gate: the workspace returns to the baseline
    assert (
        cli("approve", "b1-apr-0002", "--decision", "abort", "--runs-dir", str(runs)).exit_code == 0
    )
    res = cli("resume", "b1", *base)
    assert "aborted" in res.output, res.output
    assert files(run / "workspace") == files(run / "baseline")
    assert (run / "rolled_back_workspace" / "app" / "shard.py").exists()  # evidence kept
    rollbacks = [e for e in audit_of(run) if e["event"] == "rollback"]
    assert len(rollbacks) == 1 and rollbacks[0]["reason"] == "aborted"
    assert rollbacks[0]["undone"] == ["B5", "B4", "B3", "B2", "B1"]

    # 3. reports
    one = cli("report", "b1", "--runs-dir", str(runs)).output
    assert "rollbacks 1" in one and "parallel groups 1" in one
    agg = cli("report", "--all", "--runs-dir", str(runs)).output
    assert "runs: 1" in agg and "rollbacks: 1" in agg


def audit_of(run: Path) -> list[dict]:
    return [json.loads(x) for x in (run / "audit.jsonl").read_text().splitlines()]
