"""T102 / OR-103, OR-115: the Tester blocks a release on baseline regressions."""

from __future__ import annotations

from pathlib import Path

from agentflow import brownfield
from agentflow.agents.tester import run_checks

GOOD = "def f():\n    return 1\n"
TEST = "from app.m import f\n\n\ndef test_f():\n    assert f() == 1\n"


def setup(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / "base"
    (base / "app").mkdir(parents=True)
    (base / "tests").mkdir()
    (base / "app" / "__init__.py").write_text("")
    (base / "app" / "m.py").write_text(GOOD)
    (base / "tests" / "test_m.py").write_text(TEST)
    run = tmp_path / "run"
    run.mkdir()
    brownfield.seed(run, base)
    return run, run / "workspace"


def verdict(checks):
    return {c.name: c.status for c in checks}


def test_unchanged_baseline_passes_the_regression_check(tmp_path):
    run, ws = setup(tmp_path)
    assert verdict(run_checks(ws, 120, run_dir=run))["regression"] == "passed"


def test_a_regression_fails_it(tmp_path):
    run, ws = setup(tmp_path)
    (ws / "app" / "m.py").write_text("def f():\n    return 9\n")
    checks = run_checks(ws, 120, run_dir=run)
    assert verdict(checks)["regression"] == "failed"


def test_editing_the_baseline_test_to_hide_it_is_caught(tmp_path):
    run, ws = setup(tmp_path)
    (ws / "app" / "m.py").write_text("def f():\n    return 9\n")
    (ws / "tests" / "test_m.py").write_text("def test_f():\n    assert True\n")
    reg = next(c for c in run_checks(ws, 120, run_dir=run) if c.name == "regression")
    assert reg.status == "failed" and "protected file" in reg.detail


def test_a_greenfield_run_has_no_regression_check(tmp_path):
    ws = tmp_path / "w"
    (ws / "app").mkdir(parents=True)
    (ws / "tests").mkdir()
    (ws / "app" / "__init__.py").write_text("")
    (ws / "app" / "m.py").write_text(GOOD)
    (ws / "tests" / "test_m.py").write_text(TEST)
    assert "regression" not in verdict(run_checks(ws, 120))
