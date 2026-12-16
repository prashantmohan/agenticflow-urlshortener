from pathlib import Path

import pytest

from agentflow import brownfield


@pytest.fixture
def base(tmp_path: Path) -> Path:
    b = tmp_path / "base"
    (b / "app").mkdir(parents=True)
    (b / "tests").mkdir()
    (b / "app" / "__init__.py").write_text("")
    (b / "app" / "m.py").write_text("def f():\n    return 1\n")
    (b / "tests" / "test_m.py").write_text(
        "from app.m import f\n\n\ndef test_f():\n    assert f() == 1\n"
    )
    (b / "x.db").write_text("junk")
    return b


def test_seed_copies_and_hashes(tmp_path, base):
    run = tmp_path / "run"
    run.mkdir()
    info = brownfield.seed(run, base)
    assert (run / "workspace" / "app" / "m.py").exists()
    assert (run / "baseline" / "tests" / "test_m.py").exists()
    assert "x.db" not in info["files"]
    assert info["tests"] == ["tests/test_m.py"]
    assert "tests/test_m.py::test_f" in (run / "baseline_summary.txt").read_text()


def test_seed_rejects_missing_or_testless_baseline(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    with pytest.raises(FileNotFoundError):
        brownfield.seed(run, tmp_path / "nope")
    empty = tmp_path / "e"
    empty.mkdir()
    (empty / "a.py").write_text("")
    with pytest.raises(ValueError):
        brownfield.seed(run, empty)


def test_regression_passes_then_fails_when_code_breaks(tmp_path, base):
    run = tmp_path / "run"
    run.mkdir()
    brownfield.seed(run, base)
    ws = run / "workspace"
    ok, _ = brownfield.regression_run(run, ws, 60)
    assert ok
    (ws / "app" / "m.py").write_text("def f():\n    return 2\n")
    ok, out = brownfield.regression_run(run, ws, 60)
    assert not ok and "failed" in out


def test_editing_a_baseline_test_cannot_hide_a_regression(tmp_path, base):
    run = tmp_path / "run"
    run.mkdir()
    brownfield.seed(run, base)
    ws = run / "workspace"
    (ws / "app" / "m.py").write_text("def f():\n    return 2\n")
    (ws / "tests" / "test_m.py").write_text("def test_f():\n    assert True\n")
    ok, _ = brownfield.regression_run(run, ws, 60)
    assert not ok  # the pristine test is used
    assert brownfield.protected_violations(run, ws) == [
        "tests/test_m.py: baseline test file was modified"
    ]
    (ws / "tests" / "test_m.py").unlink()
    assert "removed" in brownfield.protected_violations(run, ws)[0]
