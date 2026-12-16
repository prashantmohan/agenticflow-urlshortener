"""T17 / OR-19, OR-20, OR-21: the greenfield scenario end to end with no key and no network."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from agentflow.cli import main

pytestmark = pytest.mark.slow

REQ = Path(__file__).parent.parent / "scenarios" / "greenfield.md"


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for name in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "AGENTFLOW_PROVIDER"):
        monkeypatch.delenv(name, raising=False)


def cli(*args: str):
    return CliRunner().invoke(main, list(args))


def run_to_completion(runs: Path, run_id: str, *extra: str) -> None:
    res = cli("run", str(REQ), "--no-prompt", "--run-id", run_id, "--runs-dir", str(runs), *extra)
    assert res.exit_code == 0, res.output
    assert "paused (stage: deploy_gate)" in res.output  # only the deploy gate stops this run
    res = cli("approve", f"{run_id}-apr-0001", "--runs-dir", str(runs), "--decision", "approve")
    assert res.exit_code == 0, res.output
    res = cli("resume", run_id, "--runs-dir", str(runs), *extra)
    assert res.exit_code == 0 and "completed" in res.output, res.output


def test_offline_greenfield_run_builds_tests_releases_and_completes(tmp_path):
    runs = tmp_path / "runs"
    run_to_completion(runs, "g1", "--provider", "offline")
    run = runs / "g1"
    summary = (run / "SUMMARY.md").read_text()
    assert "smoke test: passed" in summary and "not model-generated" in summary
    assert "Tier C scale" in summary  # the limits are stated, not hidden
    assert (run / "DEPLOY.md").exists() and sorted(p.name for p in (run / "diffs").iterdir()) == [
        "T1.diff",
        "T2.diff",
        "T3.diff",
        "T4.diff",
    ]
    # the generated product's own tests pass when run by someone else
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=run / "workspace",
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stdout


def test_report_labels_the_run_as_offline(tmp_path):
    runs = tmp_path / "runs"
    run_to_completion(runs, "g1", "--provider", "offline")
    rep = cli("report", "g1", "--runs-dir", str(runs)).output
    assert "providers: offline" in rep and "canned reference" in rep
    assert "cost $0.0000" in rep


def test_provider_can_come_from_the_environment_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTFLOW_PROVIDER", "offline")
    run_to_completion(tmp_path / "runs", "g1")


def test_recorded_run_replays_with_no_provider_at_all(tmp_path):
    cache = tmp_path / "rec"
    run_to_completion(
        tmp_path / "a", "g1", "--provider", "offline", "--mode", "record", "--cache-dir", str(cache)
    )
    assert any(cache.iterdir())
    run_to_completion(tmp_path / "b", "g2", "--mode", "replay", "--cache-dir", str(cache))
    assert (tmp_path / "b" / "g2" / "SUMMARY.md").exists()


def test_deploy_is_never_skipped(tmp_path):
    runs = tmp_path / "runs"
    cfg = tmp_path / "c.yaml"
    cfg.write_text("auto_approve: [deploy, ambiguity, budget]\n")
    res = cli(
        "run",
        str(REQ),
        "--no-prompt",
        "--run-id",
        "g1",
        "--runs-dir",
        str(runs),
        "--provider",
        "offline",
        "--config",
        str(cfg),
    )
    assert "paused (stage: deploy_gate)" in res.output


def test_a_relative_runs_dir_works_the_way_the_readme_uses_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the README runs with the default relative `runs/` folder
    run_to_completion(Path("runs"), "g1", "--provider", "offline")
    assert "smoke test: passed" in (tmp_path / "runs" / "g1" / "SUMMARY.md").read_text()
