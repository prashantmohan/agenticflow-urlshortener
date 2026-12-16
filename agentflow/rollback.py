"""Undo journal and rollback (OR-311 to OR-314).

Before the Coder writes a file it records what was there. Undoing a task restores those files,
newest task first, so any prefix of the work can be recovered exactly. The baseline copy of a
brownfield run is never touched.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .schemas import TaskPlan

_ORDER = "journal/order.json"


def _dir(run_dir: Path) -> Path:
    d = run_dir / "journal"
    d.mkdir(parents=True, exist_ok=True)
    return d


def record_before(run_dir: Path, ws: Path, task_id: str, paths: list[str]) -> None:
    """Remember the current content of every file the task is about to write."""
    entries: dict[str, str | None] = {}
    for rel in paths:
        dest = ws / rel
        entries[rel] = dest.read_text(encoding="utf-8") if dest.is_file() else None
    (_dir(run_dir) / f"{task_id}.json").write_text(json.dumps(entries), encoding="utf-8")
    order = applied_order(run_dir)
    if task_id in order:
        order.remove(task_id)
    order.append(task_id)
    (run_dir / _ORDER).write_text(json.dumps(order), encoding="utf-8")


def applied_order(run_dir: Path) -> list[str]:
    path = run_dir / _ORDER
    return list(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else []


def _undo_one(run_dir: Path, ws: Path, task_id: str) -> list[str]:
    entries: dict[str, str | None] = json.loads(
        (run_dir / "journal" / f"{task_id}.json").read_text(encoding="utf-8")
    )
    restored: list[str] = []
    for rel, before in entries.items():
        dest = (ws / rel).resolve()
        if ws.resolve() not in dest.parents:
            continue  # a journal can never reach outside the workspace
        if before is None:
            if dest.exists():
                dest.unlink()
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(before, encoding="utf-8")
        restored.append(rel)
    return restored


def undo_tasks(run_dir: Path, task_ids: list[str]) -> dict[str, list[str]]:
    """Undo the named tasks. The caller passes them newest first."""
    ws = run_dir / "workspace"
    out: dict[str, list[str]] = {}
    for tid in task_ids:
        out[tid] = _undo_one(run_dir, ws, tid)
    remaining = [t for t in applied_order(run_dir) if t not in set(task_ids)]
    (run_dir / _ORDER).write_text(json.dumps(remaining), encoding="utf-8")
    for tid in task_ids:
        (run_dir / "journal" / f"{tid}.json").unlink(missing_ok=True)
    return out


def tasks_after(run_dir: Path, task_id: str) -> list[str]:
    """Tasks applied after `task_id`, newest first. Raises if it was never applied."""
    order = applied_order(run_dir)
    if task_id not in order:
        raise ValueError(f"task '{task_id}' has not been applied in this run")
    return list(reversed(order[order.index(task_id) + 1 :]))


def rollback_to(run_dir: Path, task_id: str | None) -> dict[str, Any]:
    """Undo everything applied after `task_id`, or everything when it is None. Marks the undone
    tasks pending with a fresh attempt budget so the run can resume and redo them."""
    if task_id is None:
        ids = list(reversed(applied_order(run_dir)))
    else:
        ids = tasks_after(run_dir, task_id)
    files = undo_tasks(run_dir, ids)
    plan_path = run_dir / "tasks.json"
    if plan_path.exists():
        plan = TaskPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
        for t in plan.tasks:
            if t.id in ids:
                t.status = "pending"
                t.attempts = 0
        plan_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return {"undone": ids, "files": files}


def keep_evidence(run_dir: Path) -> Path | None:
    """Copy the workspace to rolled_back_workspace/ before it is restored."""
    ws = run_dir / "workspace"
    if not ws.exists():
        return None
    dest = run_dir / "rolled_back_workspace"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(ws, dest, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return dest
