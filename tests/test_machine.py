import pytest

from agentflow.config import Config
from agentflow.gates import GateTrigger
from agentflow.llm import BudgetExceeded, RateLimited
from agentflow.machine import NotDecided, Orchestrator, RunPaused, StageResult
from agentflow.runstore import RunStore

ORDER = [
    ("specifying", "spec_gate"),
    ("spec_gate", "planning"),
    ("planning", "executing"),
    ("executing", "verifying"),
    ("verifying", "releasing"),
    ("releasing", "deploy_gate"),
    ("deploy_gate", "deploying"),
    ("deploying", "reporting"),
    ("reporting", "completed"),
]


class Recorder:
    """Stub handlers that record the order stages ran and the feedback each one saw."""

    def __init__(self, overrides=None):
        self.visited: list[str] = []
        self.feedback: dict[str, list] = {}
        self.overrides = overrides or {}

    def handlers(self):
        out = {}
        for stage, nxt in ORDER:
            out[stage] = self._make(stage, nxt)
        return out

    def _make(self, stage, nxt):
        def handler(ctx):
            self.visited.append(stage)
            self.feedback.setdefault(stage, []).append(ctx.feedback)
            if stage in self.overrides:
                return self.overrides[stage](ctx)
            return StageResult(nxt)

        return handler


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.010
        return self.t


def make(tmp_path, rec=None, config=None, until=None, run_id="r1"):
    store = RunStore(tmp_path, run_id)
    if not store.exists():
        store.create("greenfield", "build it")
    rec = rec or Recorder()
    orch = Orchestrator(store, rec.handlers(), config or Config(), until=until, clock=FakeClock())
    return orch, rec, store


def gate_once(reason, stage_next):
    """An override that raises a gate the first time and passes after."""
    seen = {"n": 0}

    def fn(ctx):
        seen["n"] += 1
        if seen["n"] == 1:
            return StageResult(stage_next, gate=GateTrigger(reason, "please look"))
        return StageResult(stage_next)

    return fn


def test_happy_path_reaches_completed_in_order(tmp_path):
    orch, rec, _ = make(tmp_path)
    state = orch.run()
    assert state.status == "completed" and state.stage == "completed"
    assert rec.visited == [s for s, _ in ORDER]


def test_gate_pauses_and_refuses_to_run_until_resumed(tmp_path):
    rec = Recorder({"spec_gate": gate_once("ambiguity", "planning")})
    orch, _, store = make(tmp_path, rec)
    state = orch.run()
    assert state.status == "paused" and state.paused_from == "spec_gate"
    assert state.pending_approval_id
    with pytest.raises(RunPaused):
        orch.run()
    with pytest.raises(NotDecided):
        orch.resume()
    assert store.load().status == "paused"  # nothing changed


def test_approve_then_resume_continues_to_the_next_stage(tmp_path):
    rec = Recorder({"spec_gate": gate_once("ambiguity", "planning")})
    orch, _, _ = make(tmp_path, rec)
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "approve", comment="use 302")
    state = orch.resume()
    assert state.status == "completed"
    assert rec.visited.count("spec_gate") == 1  # approving does not re-run the gate stage
    assert rec.feedback["planning"] == ["use 302"]  # the answer reaches the next stage


def test_run_survives_a_process_restart_while_paused(tmp_path):
    rec = Recorder({"spec_gate": gate_once("ambiguity", "planning")})
    orch, _, _ = make(tmp_path, rec)
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "approve")

    # a brand-new orchestrator and store object, as if the process had exited
    store2 = RunStore(tmp_path, "r1")
    orch2 = Orchestrator(store2, rec.handlers(), Config(), clock=FakeClock())
    assert orch2.resume().status == "completed"


def test_reject_goes_back_to_specifying_with_feedback(tmp_path):
    rec = Recorder({"spec_gate": gate_once("ambiguity", "planning")})
    orch, _, _ = make(tmp_path, rec)
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "reject", comment="too vague")
    state = orch.resume()
    assert state.status == "completed"
    assert rec.visited[:4] == ["specifying", "spec_gate", "specifying", "spec_gate"]
    assert rec.feedback["specifying"] == [None, "too vague"]


def test_repeated_rejection_fails_the_run(tmp_path):
    def always_gate(ctx):
        return StageResult("planning", gate=GateTrigger("ambiguity", "still unclear"))

    cfg = Config(max_rejections=2)
    orch, _, _ = make(tmp_path, Recorder({"spec_gate": always_gate}), cfg)
    state = orch.run()
    for _ in range(3):
        if state.status != "paused":
            break
        orch.approvals.decide(state.pending_approval_id, "reject", comment="no")
        state = orch.resume()
    assert state.status == "failed"
    assert "rejected 3 times at 'spec_gate'" in state.failure_reason


def test_abort_ends_the_run(tmp_path):
    rec = Recorder({"spec_gate": gate_once("ambiguity", "planning")})
    orch, _, _ = make(tmp_path, rec)
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "abort", comment="wrong idea")
    state = orch.resume()
    assert state.status == "aborted"
    assert "planning" not in rec.visited


def test_edit_passes_the_comment_forward_like_approve(tmp_path):
    rec = Recorder({"spec_gate": gate_once("low_confidence", "planning")})
    orch, _, _ = make(tmp_path, rec)
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "edit", comment="assume 302")
    orch.resume()
    assert rec.feedback["planning"] == ["assume 302"]


def test_budget_exception_becomes_a_budget_gate_and_reruns_the_stage(tmp_path):
    calls = {"n": 0}

    def flaky(ctx):
        calls["n"] += 1
        if calls["n"] == 1:
            raise BudgetExceeded("planning", "tokens in 1000/1000")
        return StageResult("executing")

    orch, rec, _ = make(tmp_path, Recorder({"planning": flaky}))
    paused = orch.run()
    assert paused.status == "paused" and paused.paused_from == "planning"
    req = orch.approvals.get(paused.pending_approval_id)
    assert req.reason == "budget" and "1000/1000" in req.summary

    orch.approvals.decide(req.id, "approve", comment="limit raised")
    assert orch.resume().status == "completed"
    assert rec.visited.count("planning") == 2


def test_provider_rate_limit_is_also_a_budget_gate(tmp_path):
    def limited(ctx):
        raise RateLimited("gemini rate limit (HTTP 429)")

    orch, _, _ = make(tmp_path, Recorder({"planning": limited}))
    paused = orch.run()
    assert orch.approvals.get(paused.pending_approval_id).reason == "budget"


def test_budget_gate_cannot_be_auto_approved_even_if_configured(tmp_path):
    def over(ctx):
        raise BudgetExceeded("planning", "cap")

    cfg = Config(auto_approve=["budget", "deploy", "ambiguity"])
    orch, _, _ = make(tmp_path, Recorder({"planning": over}), cfg)
    assert orch.run().status == "paused"


def test_deploy_gate_cannot_be_auto_approved_even_if_configured(tmp_path):
    cfg = Config(auto_approve=["deploy", "low_confidence"])
    rec = Recorder({"deploy_gate": gate_once("deploy", "deploying")})
    orch, _, _ = make(tmp_path, rec, cfg)
    state = orch.run()
    assert state.status == "paused" and state.paused_from == "deploy_gate"


def test_configured_gate_is_auto_approved_and_logged_as_automatic(tmp_path):
    cfg = Config(auto_approve=["low_confidence"])
    rec = Recorder({"spec_gate": gate_once("low_confidence", "planning")})
    orch, _, store = make(tmp_path, rec, cfg)
    assert orch.run().status == "completed"
    decisions = [e for e in store.audit().read() if e["event"] == "approval_decision"]
    assert len(decisions) == 1
    assert decisions[0]["automatic"] is True and decisions[0]["decided_by"] == "policy"


def test_reject_at_deploy_gate_skips_deploy_and_reports(tmp_path):
    rec = Recorder({"deploy_gate": gate_once("deploy", "deploying")})
    orch, _, _ = make(tmp_path, rec)
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "reject", comment="not yet")
    state = orch.resume()
    assert state.status == "completed"
    assert "deploying" not in rec.visited and "reporting" in rec.visited


def test_missing_handler_fails_the_run_with_a_clear_reason(tmp_path):
    store = RunStore(tmp_path, "r1")
    store.create("greenfield", "x")
    orch = Orchestrator(store, {"specifying": lambda ctx: StageResult("spec_gate")}, Config())
    state = orch.run()
    assert state.status == "failed"
    assert "stage 'spec_gate' has no handler" in state.failure_reason


def test_illegal_transition_fails_the_run(tmp_path):
    rec = Recorder({"specifying": lambda ctx: StageResult("executing")})
    orch, _, _ = make(tmp_path, rec)
    state = orch.run()
    assert state.status == "failed"
    assert "illegal transition specifying -> executing" in state.failure_reason


def test_handler_exception_fails_the_run_and_is_audited(tmp_path):
    def boom(ctx):
        raise ValueError("bad plan")

    orch, _, store = make(tmp_path, Recorder({"planning": boom}))
    state = orch.run()
    assert state.status == "failed" and state.failure_reason == "ValueError: bad plan"
    events = store.audit().read()
    assert any(e["event"] == "stage_error" and e["stage"] == "planning" for e in events)


def test_until_stops_before_the_stage_and_a_later_run_continues(tmp_path):
    orch, rec, _ = make(tmp_path, until="executing")
    state = orch.run()
    assert state.status == "running" and state.stage == "executing"
    assert "executing" not in rec.visited

    orch.until = None
    assert orch.run().status == "completed"


def test_runaway_loop_is_stopped_by_max_steps(tmp_path):
    rec = Recorder({"executing": lambda ctx: StageResult("executing")})
    orch, _, _ = make(tmp_path, rec, Config(max_steps=20))
    state = orch.run()
    assert state.status == "failed" and "max_steps" in state.failure_reason


def test_stage_durations_use_the_injected_clock(tmp_path):
    orch, _, store = make(tmp_path)
    orch.run()
    finished = [e for e in store.audit().read() if e["event"] == "stage_finished"]
    assert len(finished) == len(ORDER)
    assert all(e["duration_ms"] == 10.0 and e["outcome"] == "ok" for e in finished)


def test_resume_when_not_paused_is_an_error(tmp_path):
    orch, _, _ = make(tmp_path)
    orch.run()
    with pytest.raises(RuntimeError, match="not paused"):
        orch.resume()
