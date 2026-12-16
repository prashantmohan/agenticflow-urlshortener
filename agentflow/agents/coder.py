"""Coder agent (OR-15): one task at a time, whole-file output, scope-guarded, applied by the
harness. The model never writes to disk; the orchestrator does, after the checks pass.
"""

from __future__ import annotations

import difflib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from .. import rollback
from ..gates import evaluate_retries, evaluate_task
from ..llm import BudgetExceeded, LLMClient, RateLimited
from ..machine import Handler, RunContext, StageResult
from ..migrations import is_migration_path, migration_summary
from ..schemas import Spec, Task, TaskPlan, ready_tasks
from ..scope import check_scope
from .base import AgentOutputError, run_json_agent
from .handlers import _schema_text, load_prompt

MAX_CONTEXT_FILE = 20_000


class FileWrite(BaseModel):
    path: str
    content: str


class CoderOutput(BaseModel):
    files: list[FileWrite] = Field(min_length=1)
    notes: str = ""


def workspace(ctx: RunContext) -> Path:
    return (ctx.store.dir / "workspace").resolve()  # absolute: subprocesses change directory


def _existing(ws: Path, task: Task) -> str:
    chunks = []
    for rel in task.file_scope:
        if any(c in rel for c in "*?"):
            continue
        path = ws / rel
        if path.is_file():
            chunks.append(f"### {rel}\n{path.read_text(encoding='utf-8')[:MAX_CONTEXT_FILE]}")
    return "\n\n".join(chunks) or "(no files yet)"


def _last_decision(ctx: RunContext) -> str | None:
    for event in reversed(ctx.audit.read()):
        if event.get("event") == "approval_decision":
            return str(event.get("decision"))
    return None


def _apply(ws: Path, out: CoderOutput, diffs_dir: Path, task_id: str) -> list[str]:
    diffs_dir.mkdir(parents=True, exist_ok=True)
    rollback.record_before(diffs_dir.parent, ws, task_id, [f.path for f in out.files])
    diff_lines: list[str] = []
    for f in out.files:
        dest = ws / f.path
        old = dest.read_text(encoding="utf-8").splitlines(keepends=True) if dest.exists() else []
        new = f.content.splitlines(keepends=True)
        diff_lines += difflib.unified_diff(old, new, f"a/{f.path}", f"b/{f.path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(f.content, encoding="utf-8")
    (diffs_dir / f"{task_id}.diff").write_text("".join(diff_lines), encoding="utf-8")
    return [f.path for f in out.files]


def make_coder_handler(client: LLMClient) -> Handler:
    def generate(ctx: RunContext, spec: Spec, task: Task, ws: Path) -> CoderOutput:
        """The model call for one task. It reads shared state but writes none, so branches of a
        parallel group can run it at the same time."""
        cfg = ctx.config.stages["coder"]
        fix = ctx.state.data.get("fix_feedback", {}).get(task.id)
        prompt = (
            f"TASK_ID: {task.id}\n\n## Task\n{task.model_dump_json()}"
            f"\n\n## Specification\n{spec.model_dump_json()}"
            f"\n\n## Current files in scope\n{_existing(ws, task)}"
            + (f"\n\n## Test output to fix\n{fix}" if fix else "")
            + (f"\n\n## Human feedback to apply\n{ctx.feedback}" if ctx.feedback else "")
            + f"\n\n## JSON schema\n{_schema_text(CoderOutput)}"
        )
        return run_json_agent(
            client,
            ctx.audit,
            stage="coder",
            model=cfg.model,
            system=load_prompt("coder"),
            prompt=prompt,
            schema=CoderOutput,
            validate=lambda o: check_scope([f.path for f in o.files], task.file_scope),
            max_repairs=ctx.config.max_repairs,
            max_output_tokens=min(cfg.max_out, 16_000),
        )

    def finish(ctx: RunContext, plan: TaskPlan, task: Task, out: CoderOutput, ws: Path) -> None:
        paths = _apply(ws, out, ctx.store.dir / "diffs", task.id)
        task.status = "done"
        ctx.state.data.get("fix_feedback", {}).pop(task.id, None)
        ctx.audit.log("task_applied", task_id=task.id, files=paths, notes=out.notes[:200])

    def handler(ctx: RunContext) -> StageResult:
        plan = ctx.store.read_model("tasks.json", TaskPlan)
        spec = ctx.store.read_model("spec.json", Spec)
        held = [t for t in plan.tasks if (ctx.store.dir / f"pending_{t.id}.json").exists()]
        group = held[:1] or ready_tasks(plan, ctx.config.max_parallel)
        if not group:
            if all(t.status == "done" for t in plan.tasks):
                return StageResult("verifying")
            raise RuntimeError("no task is ready: the rest are blocked by dependencies")

        for task in group:
            last_error = ctx.state.data.get("last_error", {}).get(task.id, "")
            gate = evaluate_retries(task, ctx.config, last_error)
            if gate:
                task.attempts = 0  # a human decision grants a fresh budget
                ctx.store.write_model("tasks.json", plan)
                return StageResult("executing", gate=gate)

        ws = workspace(ctx)
        task = group[0]
        pending = ctx.store.dir / f"pending_{task.id}.json"
        if pending.exists():  # a risky change was held for a human
            if _last_decision(ctx) == "reject":
                pending.unlink()  # refused: write a new one (falls through to generation)
            else:
                out = CoderOutput.model_validate_json(pending.read_text(encoding="utf-8"))
                finish(ctx, plan, task, out, ws)
                pending.unlink()
                ctx.store.write_model("tasks.json", plan)
                return StageResult("executing")
            group = [task]

        started = time.perf_counter()
        results: dict[str, tuple[CoderOutput | None, list[str], float]] = {}
        fatal: Exception | None = None

        def branch(t: Task) -> tuple[CoderOutput | None, list[str], float]:
            t0 = time.perf_counter()
            try:
                return generate(ctx, spec, t, ws), [], (time.perf_counter() - t0) * 1000
            except AgentOutputError as exc:
                return None, exc.errors[:5], (time.perf_counter() - t0) * 1000

        if len(group) == 1:
            try:
                results[group[0].id] = branch(group[0])
            except (BudgetExceeded, RateLimited) as exc:
                fatal = exc
        else:
            ctx.audit.log("parallel_group_started", tasks=[t.id for t in group])
            with ThreadPoolExecutor(max_workers=len(group)) as pool:
                futures = {t.id: pool.submit(branch, t) for t in group}
                for tid, fut in futures.items():  # the join: wait for every branch
                    try:
                        results[tid] = fut.result()
                    except (BudgetExceeded, RateLimited) as exc:
                        fatal = fatal or exc
        if fatal is not None:
            raise fatal

        # Join: handle results one at a time, in plan order, so the outcome is deterministic.
        gate = None
        applied: list[str] = []
        failed: list[str] = []
        for t in group:
            made, errors, _ms = results[t.id]
            if made is None:
                t.attempts += 1
                ctx.state.data.setdefault("last_error", {})[t.id] = "; ".join(errors[:2])
                ctx.audit.log("task_attempt_failed", task_id=t.id, errors=errors)
                failed.append(t.id)
                continue
            risky = evaluate_task(
                t, [f.path for f in made.files], [], ctx.config, [str(ctx.store.dir)]
            )
            if risky:
                if gate is not None:
                    continue  # one held change at a time; this branch is regenerated later
                sql = {f.path: f.content for f in made.files if is_migration_path(f.path)}
                if sql:
                    risky.summary += f" | {migration_summary(sql)}"
                held_file = ctx.store.dir / f"pending_{t.id}.json"
                held_file.write_text(made.model_dump_json(), encoding="utf-8")
                risky.artifact_paths.append(str(held_file))
                gate = risky
                continue
            finish(ctx, plan, t, made, ws)
            applied.append(t.id)
        ctx.store.write_model("tasks.json", plan)
        if len(group) > 1:
            wall = (time.perf_counter() - started) * 1000
            ctx.audit.log(
                "parallel_group_joined",
                tasks=[t.id for t in group],
                applied=applied,
                failed=failed,
                held=gate.task_id if gate else None,
                wall_ms=round(wall, 1),
                branch_ms=round(sum(r[2] for r in results.values()), 1),
            )
        return StageResult("executing", gate=gate) if gate else StageResult("executing")

    return handler
