"""Spec to task to test traceability (OR-18). This is the spec-driven gate."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

REQ_RE = re.compile(r"^- \*\*(OR-\d+)\*\*", re.M)
HDR_RE = re.compile(r"^### (T\d+)\b", re.M)
FIELD_RE = re.compile(r"^- ([a-z ]+): (.*)$", re.M)
STATUSES = {"todo", "done"}


@dataclass
class TaskInfo:
    id: str
    satisfies: list[str] = field(default_factory=list)
    depends: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    status: str = ""


def _items(value: str) -> list[str]:
    parts = [p.strip() for p in value.split(",")]
    return [p for p in parts if p and p.lower() != "none"]


def parse_requirements(text: str) -> list[str]:
    return REQ_RE.findall(text)


def parse_tasks(text: str) -> list[TaskInfo]:
    headers = list(HDR_RE.finditer(text))
    tasks: list[TaskInfo] = []
    for i, h in enumerate(headers):
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        block = text[h.end() : end]
        fields = {m.group(1).strip(): m.group(2).strip() for m in FIELD_RE.finditer(block)}
        tasks.append(
            TaskInfo(
                id=h.group(1),
                satisfies=_items(fields.get("satisfies", "")),
                depends=_items(fields.get("depends", "")),
                tests=_items(fields.get("tests", "")),
                status=fields.get("status", ""),
            )
        )
    return tasks


def check_traceability(spec_md: Path, tasks_md: Path, repo_root: Path) -> list[str]:
    errors: list[str] = []
    reqs = parse_requirements(spec_md.read_text(encoding="utf-8"))
    tasks = parse_tasks(tasks_md.read_text(encoding="utf-8"))

    for rid in sorted({r for r in reqs if reqs.count(r) > 1}):
        errors.append(f"requirement {rid} is defined more than once")
    known_reqs = set(reqs)
    task_ids = [t.id for t in tasks]
    for tid in sorted({t for t in task_ids if task_ids.count(t) > 1}):
        errors.append(f"task {tid} is defined more than once")
    by_id = {t.id: t for t in tasks}

    covered: set[str] = set()
    for t in tasks:
        if t.status not in STATUSES:
            errors.append(f"{t.id}: status must be one of {sorted(STATUSES)}, got '{t.status}'")
        if not t.satisfies:
            errors.append(f"{t.id}: cites no requirement")
        for rid in t.satisfies:
            if rid not in known_reqs:
                errors.append(f"{t.id}: cites unknown requirement {rid}")
            covered.add(rid)
        for dep in t.depends:
            if dep not in by_id:
                errors.append(f"{t.id}: depends on unknown task {dep}")
            elif t.status == "done" and by_id[dep].status != "done":
                errors.append(f"{t.id}: is done but depends on {dep}, which is {by_id[dep].status}")
        if t.status == "done":
            if not t.tests:
                errors.append(f"{t.id}: is done but lists no tests")
            for path in t.tests:
                if not (repo_root / path).is_file():
                    errors.append(f"{t.id}: is done but test file '{path}' does not exist")

    for rid in sorted(known_reqs - covered):
        errors.append(f"requirement {rid} is not covered by any task")
    return errors


def check_all(specs_dir: Path, repo_root: Path) -> dict[str, list[str]]:
    results: dict[str, list[str]] = {}
    for d in sorted(p for p in specs_dir.iterdir() if p.is_dir()):
        spec, tasks = d / "spec.md", d / "tasks.md"
        if spec.exists() and tasks.exists():
            results[d.name] = check_traceability(spec, tasks, repo_root)
    return results
