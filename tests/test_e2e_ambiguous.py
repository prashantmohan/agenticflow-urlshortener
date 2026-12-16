"""T207 / M2 exit test: an ambiguous requirement pauses with questions, scripted answers are
recorded with their sources, and the run then plans, builds the accounts, roles and web app,
passes baseline plus new tests and stops at the deploy gate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from agentflow.cli import main

pytestmark = pytest.mark.slow
ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for name in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "AGENTFLOW_PROVIDER"):
        monkeypatch.delenv(name, raising=False)


def cli(*args: str):
    return CliRunner().invoke(main, list(args))


def test_ambiguous_run_asks_then_builds_the_business_layer(tmp_path):
    runs = tmp_path / "runs"
    base = ["--runs-dir", str(runs), "--provider", "offline"]
    res = cli("run", str(ROOT / "scenarios/ambiguous.md"), "--scenario", "ambiguous",
              "--no-prompt", "--run-id", "a1", *base)  # fmt: skip
    run = runs / "a1"
    # 1. paused at the ambiguity gate: nothing planned, nothing built
    assert "paused" in res.output and "spec_gate" in res.output, res.output
    assert not (run / "tasks.json").exists()
    assert not (run / "workspace/app/portal.py").exists()
    first = json.loads((run / "spec.json").read_text(encoding="utf-8"))
    assert 3 <= len(first["open_questions"]) <= 7 and first["conflicts"]
    pending = cli("approvals", "--runs-dir", str(runs)).output
    assert "[ambiguity]" in pending and "Q-1:" in pending and "C-1:" in pending
    # 2. a scripted answer: Q-1 by number, C-1 by letter; the rest take the recommended default
    res = cli("approve", "a1-apr-0001", "--decision", "approve", "--runs-dir", str(runs),
              "--comment", "Q-1: 1\nC-1: A", "--by", "tester")  # fmt: skip
    assert res.exit_code == 0, res.output
    res = cli("resume", "a1", *base)
    assert "deploy_gate" in res.output, res.output
    answers = json.loads((run / "answers.json").read_text(encoding="utf-8"))
    by_id = {d["id"]: d["source"] for d in answers[0]["decisions"]}
    assert by_id["Q-1"] == "human" and by_id["C-1"] == "human" and by_id["Q-3"] == "default"
    spec = json.loads((run / "spec.json").read_text(encoding="utf-8"))
    assert spec["version"] == 2 and not spec["open_questions"] and not spec["conflicts"]
    assert {d["id"] for d in spec["decisions"]} == set(by_id)
    audit = (run / "audit.jsonl").read_text(encoding="utf-8")
    assert "clarification_answered" in audit
    # 3. the business layer exists and the regression check on the baseline passed
    for rel in ("app/accounts.py", "app/portal.py", "app/ui.py", "tests/test_portal.py"):
        assert (run / "workspace" / rel).exists(), rel
    checks = {c["name"]: c for c in json.loads((run / "tester.json").read_text())["checks"]}
    assert checks["regression"]["status"] == "passed", checks["regression"]
    assert checks["pytest"]["status"] == "passed" and checks["ruff"]["status"] == "passed"
    for p in (run / "baseline" / "tests").glob("test_*.py"):
        assert (run / "workspace" / "tests" / p.name).read_bytes() == p.read_bytes()
    # 4. the deploy gate can never be auto-approved; approving completes the run
    assert (
        cli("approve", "a1-apr-0002", "--decision", "approve", "--runs-dir", str(runs)).exit_code
        == 0
    )
    assert "completed" in cli("resume", "a1", *base).output
