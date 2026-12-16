"""Run folder and atomically persisted run state (OR-01)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from .audit import AuditLog, utcnow_iso
from .schemas import RunState, Scenario

M = TypeVar("M", bound=BaseModel)


class RunExists(Exception):
    pass


class RunNotFound(Exception):
    pass


class RunStore:
    def __init__(self, runs_dir: Path | str, run_id: str):
        self.runs_dir = Path(runs_dir)
        self.run_id = run_id
        self.dir = self.runs_dir / run_id

    @property
    def state_path(self) -> Path:
        return self.dir / "state.json"

    def exists(self) -> bool:
        return self.state_path.exists()

    def create(self, scenario: Scenario, requirement_text: str) -> RunState:
        if self.dir.exists():
            raise RunExists(f"run '{self.run_id}' already exists")
        self.dir.mkdir(parents=True)
        (self.dir / "requirement.md").write_text(requirement_text, encoding="utf-8")
        now = utcnow_iso()
        state = RunState(run_id=self.run_id, scenario=scenario, created_at=now, updated_at=now)
        self.save(state)
        self.audit().log("run_created", run_id=self.run_id, scenario=scenario)
        return state

    def load(self) -> RunState:
        if not self.exists():
            raise RunNotFound(f"run '{self.run_id}' not found in {self.runs_dir}")
        return RunState.model_validate_json(self.state_path.read_text(encoding="utf-8"))

    def save(self, state: RunState) -> None:
        state.updated_at = utcnow_iso()
        self._atomic_write(self.state_path, state.model_dump_json(indent=2))

    def write_model(self, name: str, model: BaseModel) -> Path:
        path = self.dir / name
        self._atomic_write(path, model.model_dump_json(indent=2))
        return path

    def read_model(self, name: str, cls: type[M]) -> M:
        return cls.model_validate_json((self.dir / name).read_text(encoding="utf-8"))

    def requirement_text(self) -> str:
        return (self.dir / "requirement.md").read_text(encoding="utf-8")

    def audit(self) -> AuditLog:
        return AuditLog(self.dir / "audit.jsonl")

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def list_runs(runs_dir: Path | str) -> list[str]:
    root = Path(runs_dir)
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "state.json").exists())
