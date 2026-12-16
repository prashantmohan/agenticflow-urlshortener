"""Gate rules: when does a human need to decide? (OR-06)"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Config
from .schemas import GateReason, Spec, Task
from .scope import match_glob

# These can never be auto-approved, even if a config asks for it.
HUMAN_ONLY: frozenset[str] = frozenset({"deploy", "ambiguity", "budget"})


@dataclass
class GateTrigger:
    reason: GateReason
    summary: str
    artifact_paths: list[str] = field(default_factory=list)
    task_id: str | None = None


def ambiguity_summary(spec: Spec) -> str:
    """What the person needs to answer from the approval card (OR-206)."""
    lines = [
        f"{len(spec.open_questions)} open question(s) and {len(spec.conflicts)} conflict(s) "
        "need an answer before planning. Reply with lines like 'Q-1: option' or 'C-1: default'; "
        "anything unanswered takes its recommended default."
    ]
    for q in spec.open_questions:
        opts = f" options: {' | '.join(q.options)};" if q.options else ""
        lines.append(f"{q.id}: {q.question}{opts} default: {q.recommended_default or 'none'}")
    for c in spec.conflicts:
        opts = f" options: {' | '.join(c.options)};" if c.options else ""
        lines.append(f"{c.id}: {c.statement}{opts} default: {c.recommended_default or 'none'}")
    return "\n".join(lines)


def evaluate_spec(
    spec: Spec, cfg: Config, artifacts: list[str] | None = None
) -> GateTrigger | None:
    arts = artifacts or []
    if spec.open_questions or spec.conflicts:
        return GateTrigger("ambiguity", ambiguity_summary(spec), arts)
    risky = [a for a in spec.assumptions if a.needs_approval and a.confidence == "low"]
    if spec.confidence < cfg.confidence_threshold or risky:
        why = f"confidence {spec.confidence:.2f} is below {cfg.confidence_threshold:.2f}"
        if risky:
            why = f"{len(risky)} low-confidence assumption(s) need approval"
        return GateTrigger("low_confidence", why, arts)
    return None


def evaluate_task(
    task: Task,
    changed_paths: list[str],
    deleted_paths: list[str],
    cfg: Config,
    artifacts: list[str] | None = None,
) -> GateTrigger | None:
    reasons: list[str] = []
    if task.risk == "high":
        reasons.append("task is marked high risk")
    reasons += [f"risk: {r}" for r in task.risk_reasons if task.risk == "high"]
    touched = [p for p in changed_paths if any(match_glob(p, g) for g in cfg.risky_paths)]
    if touched:
        reasons.append(f"touches risky paths: {', '.join(sorted(touched))}")
    if deleted_paths:
        reasons.append(f"deletes files: {', '.join(sorted(deleted_paths))}")
    if not reasons:
        return None
    return GateTrigger("risky_change", "; ".join(reasons), artifacts or [], task_id=task.id)


def evaluate_retries(task: Task, cfg: Config, last_error: str = "") -> GateTrigger | None:
    if task.attempts < cfg.max_fix_attempts:
        return None
    detail = f": {last_error}" if last_error else ""
    return GateTrigger(
        "retries_exhausted",
        f"task {task.id} failed {task.attempts} time(s){detail}",
        task_id=task.id,
    )


def deploy_gate(target: str) -> GateTrigger:
    return GateTrigger("deploy", f"approve deploy to {target}")


def is_auto_approvable(reason: str, cfg: Config) -> bool:
    return reason not in HUMAN_ONLY and reason in cfg.auto_approve
