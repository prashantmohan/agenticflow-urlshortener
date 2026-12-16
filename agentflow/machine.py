"""The orchestrator: fixed stages, legal transitions, gates that pause, resume that applies
a decision (OR-08, OR-01).

Agents are injected as stage handlers. The orchestrator knows nothing about models.
"""

from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass

from . import rollback
from .approvals import ApprovalService
from .audit import AuditLog
from .config import Config
from .gates import GateTrigger, is_auto_approvable
from .llm import BudgetExceeded, RateLimited
from .runstore import RunStore
from .schemas import RunState

ALLOWED: dict[str, set[str]] = {
    "specifying": {"spec_gate", "specifying"},  # specifying re-runs after a retries gate
    "spec_gate": {"planning", "specifying"},
    "planning": {"executing", "planning"},
    "executing": {"executing", "verifying"},
    "verifying": {"executing", "releasing"},
    "releasing": {"deploy_gate"},
    "deploy_gate": {"deploying", "reporting"},
    "deploying": {"reporting"},
    "reporting": {"completed"},
}

# Where a human "reject" sends the run. Default is to re-run the stage that paused.
REJECT_TARGET: dict[str, str] = {"spec_gate": "specifying", "deploy_gate": "reporting"}


class RunPaused(Exception):
    pass


class NotDecided(Exception):
    pass


@dataclass
class StageResult:
    next_stage: str
    gate: GateTrigger | None = None


@dataclass
class RunContext:
    store: RunStore
    state: RunState
    audit: AuditLog
    config: Config

    @property
    def feedback(self) -> str | None:
        return self.state.feedback


Handler = Callable[[RunContext], StageResult]


class Orchestrator:
    def __init__(
        self,
        store: RunStore,
        handlers: dict[str, Handler],
        config: Config,
        *,
        until: str | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self.store = store
        self.handlers = handlers
        self.config = config
        self.until = until
        self.clock = clock
        self.audit = store.audit()
        self.approvals = ApprovalService(store.dir, self.audit)

    # ---- running -----------------------------------------------------------------------

    def run(self) -> RunState:
        state = self.store.load()
        if state.status == "paused":
            raise RunPaused(
                f"run '{state.run_id}' is paused on {state.pending_approval_id}; "
                "decide, then resume"
            )
        steps = 0
        while state.status == "running":
            stage = state.stage
            if self.until and stage == self.until:
                self.audit.log("run_stopped", stage=stage, reason="until")
                break
            steps += 1
            if steps > self.config.max_steps:
                self._fail(state, f"exceeded max_steps ({self.config.max_steps})")
                break
            if stage == "created":
                state.stage = "specifying"
                self.store.save(state)
                continue
            if stage == "completed":
                state.status = "completed"
                self.store.save(state)
                self.audit.log("run_completed", run_id=state.run_id)
                break

            handler = self.handlers.get(stage)
            if handler is None:
                self._fail(state, f"stage '{stage}' has no handler (not implemented in this build)")
                break

            self.audit.log("stage_started", stage=stage)
            started = self.clock()
            ctx = RunContext(self.store, state, self.audit, self.config)
            try:
                result = handler(ctx)
            except (BudgetExceeded, RateLimited) as exc:
                self._finished(stage, started, "budget")
                self._pause(state, stage, GateTrigger("budget", str(exc)), resume_next=stage)
                break
            except Exception as exc:  # noqa: BLE001 - any handler failure fails the run, with a trace
                self._finished(stage, started, "error")
                self.audit.log("stage_error", stage=stage, trace=traceback.format_exc(limit=6))
                self._fail(state, f"{type(exc).__name__}: {exc}")
                break
            self._finished(stage, started, "gate" if result.gate else "ok")

            if result.next_stage not in ALLOWED.get(stage, set()):
                self._fail(state, f"illegal transition {stage} -> {result.next_stage}")
                break

            if result.gate:
                self.audit.log(
                    "gate_triggered",
                    stage=stage,
                    reason=result.gate.reason,
                    summary=result.gate.summary,
                )
                if is_auto_approvable(result.gate.reason, self.config):
                    self.approvals.record_automatic(
                        stage=stage,
                        reason=result.gate.reason,
                        summary=result.gate.summary,
                        task_id=result.gate.task_id,
                    )
                    state.stage = result.next_stage
                    state.feedback = None
                    self.store.save(state)
                    continue
                self._pause(state, stage, result.gate, resume_next=result.next_stage)
                break

            state.stage = result.next_stage
            state.feedback = None
            self.store.save(state)
        return self.store.load()

    # ---- resuming ----------------------------------------------------------------------

    def resume(self) -> RunState:
        state = self.store.load()
        if state.status != "paused" or not state.pending_approval_id:
            raise RuntimeError(f"run '{state.run_id}' is not paused (status: {state.status})")
        decision = self.approvals.get_decision(state.pending_approval_id)
        if decision is None:
            raise NotDecided(f"{state.pending_approval_id} has no decision yet")

        paused_from = state.paused_from or state.stage
        resume_next = state.resume_next or paused_from
        state.pending_approval_id = None
        state.paused_from = None
        state.resume_next = None

        if decision.decision == "abort":
            state.status = "aborted"
            self.store.save(state)
            self.audit.log("run_aborted", comment=decision.comment)
            self._rollback("aborted")
            return self.store.load()

        if decision.decision == "reject":
            count = state.rejections.get(paused_from, 0) + 1
            state.rejections[paused_from] = count
            if count > self.config.max_rejections:
                self._fail(state, f"rejected {count} times at '{paused_from}'")
                return self.store.load()
            state.stage = REJECT_TARGET.get(paused_from, paused_from)
            state.feedback = decision.comment or None
        else:  # approve or edit
            state.stage = resume_next
            state.feedback = decision.comment or None

        state.status = "running"
        self.store.save(state)
        self.audit.log("run_resumed", decision=decision.decision, next_stage=state.stage)
        return self.run()

    # ---- helpers -----------------------------------------------------------------------

    def _pause(self, state: RunState, stage: str, gate: GateTrigger, *, resume_next: str) -> None:
        req = self.approvals.create(
            stage=stage,
            reason=gate.reason,
            summary=gate.summary,
            artifact_paths=gate.artifact_paths,
            task_id=gate.task_id,
        )
        state.status = "paused"
        state.paused_from = stage
        state.resume_next = resume_next
        state.pending_approval_id = req.id
        self.store.save(state)
        self.audit.log("run_paused", stage=stage, reason=gate.reason, request_id=req.id)

    def _fail(self, state: RunState, reason: str) -> None:
        state.status = "failed"
        state.failure_reason = reason
        self.store.save(state)
        self.audit.log("run_failed", reason=reason)
        self._rollback("failed")

    def _rollback(self, why: str) -> None:
        """A failed or aborted run leaves no half-built product: keep the work as evidence, then
        restore the workspace to how the run found it (OR-313)."""
        run_dir = self.store.dir
        if not self.config.rollback_on_failure or not rollback.applied_order(run_dir):
            return
        evidence = rollback.keep_evidence(run_dir)
        result = rollback.rollback_to(run_dir, None)
        self.audit.log(
            "rollback",
            reason=why,
            undone=result["undone"],
            evidence=str(evidence) if evidence else None,
        )

    def _finished(self, stage: str, started: float, outcome: str) -> None:
        self.audit.log(
            "stage_finished",
            stage=stage,
            outcome=outcome,
            duration_ms=round((self.clock() - started) * 1000, 3),
        )
