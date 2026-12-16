"""Typed artifacts exchanged between stages. These are the contracts (OR-02, OR-03)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Scenario = Literal["greenfield", "brownfield", "ambiguous"]
Verification = Literal["unit_test", "api_test", "load_test", "static_check", "manual_review"]
Priority = Literal["must", "should", "could"]
Risk = Literal["low", "medium", "high"]
GateReason = Literal[
    "ambiguity", "low_confidence", "risky_change", "retries_exhausted", "budget", "deploy"
]
DecisionKind = Literal["approve", "reject", "edit", "abort"]
RunStatus = Literal["running", "paused", "completed", "failed", "aborted"]
ALL_DECISIONS: tuple[DecisionKind, ...] = ("approve", "reject", "edit", "abort")

STAGES = (
    "created",
    "specifying",
    "spec_gate",
    "planning",
    "executing",
    "verifying",
    "releasing",
    "deploy_gate",
    "deploying",
    "reporting",
    "completed",
)


class AcceptanceCriterion(BaseModel):
    id: str
    description: str
    verification: Verification
    measurable_target: str | None = None


class Requirement(BaseModel):
    id: str
    kind: Literal["functional", "non_functional"]
    text: str
    priority: Priority = "must"
    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=1)


class Assumption(BaseModel):
    id: str
    statement: str
    rationale: str = ""
    confidence: Literal["low", "medium", "high"] = "medium"
    needs_approval: bool = False


class OpenQuestion(BaseModel):
    id: str
    question: str
    why_it_matters: str = ""
    options: list[str] = Field(default_factory=list)
    recommended_default: str = ""
    blocks: list[str] = Field(default_factory=list)


class Conflict(BaseModel):
    """Two things the requirement or the project's constraints ask for that cannot both hold."""

    id: str
    statement: str
    between: list[str] = Field(default_factory=list)
    options: list[str] = Field(default_factory=list)
    recommended_default: str = ""


class Decision(BaseModel):
    """A human (or default) answer to a question or conflict, recorded for lineage."""

    id: str
    question: str
    answer: str
    source: Literal["human", "default"]


class Spec(BaseModel):
    version: int = 1
    scenario: Scenario
    summary: str
    requirements: list[Requirement] = Field(min_length=1)
    assumptions: list[Assumption] = Field(default_factory=list)
    open_questions: list[OpenQuestion] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _check_ids(self) -> Spec:
        req_ids = [r.id for r in self.requirements]
        _require_unique(req_ids, "requirement")
        criterion_ids = [c.id for r in self.requirements for c in r.acceptance_criteria]
        _require_unique(criterion_ids, "criterion")
        _require_unique([a.id for a in self.assumptions], "assumption")
        _require_unique([q.id for q in self.open_questions], "open question")
        _require_unique([c.id for c in self.conflicts], "conflict")
        known = set(req_ids)
        for q in self.open_questions:
            missing = [b for b in q.blocks if b not in known]
            if missing:
                raise ValueError(f"open question {q.id} blocks unknown requirements: {missing}")
        return self

    def criterion_ids(self) -> set[str]:
        return {c.id for r in self.requirements for c in r.acceptance_criteria}


class Task(BaseModel):
    id: str
    title: str
    description: str = ""
    depends_on: list[str] = Field(default_factory=list)
    file_scope: list[str] = Field(min_length=1)
    satisfies: list[str] = Field(default_factory=list)
    definition_of_done: list[str] = Field(default_factory=list)
    risk: Risk = "low"
    risk_reasons: list[str] = Field(default_factory=list)
    attempts: int = 0
    status: Literal["pending", "in_progress", "done", "blocked"] = "pending"


class TaskPlan(BaseModel):
    spec_version: int
    tasks: list[Task] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_graph(self) -> TaskPlan:
        ids = [t.id for t in self.tasks]
        _require_unique(ids, "task")
        known = set(ids)
        for t in self.tasks:
            if t.id in t.depends_on:
                raise ValueError(f"task {t.id} depends on itself")
            missing = [d for d in t.depends_on if d not in known]
            if missing:
                raise ValueError(f"task {t.id} depends on unknown tasks: {missing}")
        execution_order(self)  # raises on a cycle
        return self


def _require_unique(values: list[str], what: str) -> None:
    seen: set[str] = set()
    for v in values:
        if v in seen:
            raise ValueError(f"duplicate {what} id: {v}")
        seen.add(v)


def execution_order(plan: TaskPlan) -> list[str]:
    """Dependency order, stable with respect to the plan's own ordering."""
    remaining = {t.id: set(t.depends_on) for t in plan.tasks}
    order: list[str] = []
    while remaining:
        ready = [t.id for t in plan.tasks if t.id in remaining and not remaining[t.id]]
        if not ready:
            raise ValueError(f"dependency cycle among tasks: {sorted(remaining)}")
        tid = ready[0]
        order.append(tid)
        del remaining[tid]
        for deps in remaining.values():
            deps.discard(tid)
    return order


def _scopes_overlap(a: list[str], b: list[str]) -> bool:
    for x in a:
        for y in b:
            if x == y or "*" in x or "*" in y or x.startswith(y.rstrip("/") + "/") or y.startswith(
                x.rstrip("/") + "/"
            ):
                return True
    return False


def ready_tasks(plan: TaskPlan, limit: int = 1) -> list[Task]:
    """Pending tasks whose dependencies are done, in plan order. When `limit` is above 1 this is
    the largest group whose file scopes do not overlap, so the group can run at the same time."""
    done = {t.id for t in plan.tasks if t.status == "done"}
    order = {tid: i for i, tid in enumerate(execution_order(plan))}
    ready = sorted(
        (t for t in plan.tasks if t.status != "done" and set(t.depends_on) <= done),
        key=lambda t: order[t.id],
    )
    group: list[Task] = []
    for task in ready:
        if len(group) >= max(1, limit):
            break
        if all(not _scopes_overlap(task.file_scope, g.file_scope) for g in group):
            group.append(task)
    return group


def plan_coverage_errors(spec: Spec, plan: TaskPlan) -> list[str]:
    """Deterministic check that the plan covers the spec (never trust the model's claim)."""
    errors: list[str] = []
    if plan.spec_version != spec.version:
        errors.append(f"plan targets spec version {plan.spec_version}, spec is {spec.version}")
    wanted = spec.criterion_ids()
    covered = {c for t in plan.tasks for c in t.satisfies}
    for cid in sorted(covered - wanted):
        errors.append(f"task satisfies unknown criterion {cid}")
    for cid in sorted(wanted - covered):
        errors.append(f"acceptance criterion {cid} is not covered by any task")
    return errors


class ApprovalRequest(BaseModel):
    id: str
    run_id: str
    stage: str
    task_id: str | None = None
    reason: GateReason
    summary: str
    artifact_paths: list[str] = Field(default_factory=list)
    options: list[DecisionKind] = Field(default_factory=lambda: list(ALL_DECISIONS))
    created_at: str = ""


class ApprovalDecision(BaseModel):
    request_id: str
    decision: DecisionKind
    comment: str = ""
    decided_by: str = "cli"
    decided_at: str = ""
    automatic: bool = False


class RunState(BaseModel):
    run_id: str
    scenario: Scenario
    status: RunStatus = "running"
    stage: str = "created"
    paused_from: str | None = None
    resume_next: str | None = None
    pending_approval_id: str | None = None
    feedback: str | None = None
    rejections: dict[str, int] = Field(default_factory=dict)
    failure_reason: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
