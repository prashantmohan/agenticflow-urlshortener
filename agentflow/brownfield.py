"""Brownfield support: seed a run from a baseline product, protect its tests, re-run them
against the changed code (OR-101, OR-103).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IGNORE = shutil.ignore_patterns(
    "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv", "*.pyc", "*.db", "*.db-*"
)
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv"}


def _files(root: Path) -> list[Path]:
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and not (SKIP_PARTS & set(p.relative_to(root).parts))
        and p.suffix != ".pyc"
        and ".db" not in p.name
    )


def file_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in _files(root)
    }


def baseline_tests(hashes: dict[str, str]) -> list[str]:
    return sorted(p for p in hashes if re.match(r"tests/test_[^/]+\.py$", p))


def seed(run_dir: Path, baseline: Path) -> dict[str, object]:
    """Copy the baseline into `run_dir/baseline` (pristine) and `run_dir/workspace` (to change)."""
    if not baseline.is_dir():
        raise FileNotFoundError(f"baseline folder not found: {baseline}")
    pristine, workspace = run_dir / "baseline", run_dir / "workspace"
    for dest in (pristine, workspace):
        shutil.copytree(baseline, dest, ignore=IGNORE)
    hashes = file_hashes(pristine)
    if not baseline_tests(hashes):
        raise ValueError(f"baseline has no tests/test_*.py files: {baseline}")
    info: dict[str, object] = {
        "source": str(baseline),
        "files": hashes,
        "tests": baseline_tests(hashes),
    }
    (run_dir / "baseline.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    (run_dir / "baseline_summary.txt").write_text(summary(pristine, hashes), encoding="utf-8")
    return info


def summary(root: Path, hashes: dict[str, str]) -> str:
    """Text for the agents: the file list and the names of the baseline's tests."""
    lines = ["Files:"] + [f"- {p}" for p in sorted(hashes)]
    names: list[str] = []
    for rel in baseline_tests(hashes):
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        names += [f"{rel}::{m}" for m in re.findall(r"^def (test_\w+)", text, re.M)]
    return "\n".join([*lines, "", f"Baseline tests ({len(names)}):", *[f"- {n}" for n in names]])


def protected_violations(run_dir: Path, workspace: Path) -> list[str]:
    """Baseline test files that are missing or edited in the workspace."""
    info = json.loads((run_dir / "baseline.json").read_text(encoding="utf-8"))
    problems = []
    for rel in info["tests"]:
        path = workspace / rel
        if not path.exists():
            problems.append(f"{rel}: baseline test file was removed")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != info["files"][rel]:
            problems.append(f"{rel}: baseline test file was modified")
    return problems


def regression_run(run_dir: Path, workspace: Path, timeout: int) -> tuple[bool, str]:
    """Run the pristine baseline tests against the workspace's code. Returns (passed, output)."""
    pristine = run_dir / "baseline"
    info = json.loads((run_dir / "baseline.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "w"
        shutil.copytree(workspace, scratch, ignore=IGNORE)
        for rel in info["tests"]:  # the original tests, never the workspace's copies
            shutil.copy2(pristine / rel, scratch / rel)
        try:
            p = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *info["tests"]],
                cwd=scratch,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False, f"baseline tests timed out after {timeout}s"
    return p.returncode == 0, p.stdout + p.stderr
