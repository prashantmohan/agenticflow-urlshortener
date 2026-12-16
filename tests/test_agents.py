import json

from agentflow.agents import build_handlers
from agentflow.machine import Orchestrator
from agentflow.runstore import RunStore
from agentflow.schemas import Spec, TaskPlan
from tests.conftest import fixture_config
from tests.helpers import plan_dict, spec_dict


def spec_json(**kw):
    return json.dumps(spec_dict(**kw))


def plan_json(**kw):
    return json.dumps(plan_dict(**kw))


def setup(tmp_path, make_client, responses, *, scenario="greenfield", run_id="r1", cfg=None, **kw):
    store = RunStore(tmp_path / "runs", run_id)
    store.create(scenario, "Build a URL shortener.")
    client, provider, cfg = make_client(
        responses, cfg=cfg or fixture_config(), audit_path=store.dir / "audit.jsonl", **kw
    )
    orch = Orchestrator(store, build_handlers(client), cfg, until="executing")
    return orch, store, provider


def test_clean_spec_flows_straight_to_a_validated_plan(tmp_path, make_client):
    orch, store, provider = setup(
        tmp_path, make_client, {"requirements": [spec_json()], "planner": [plan_json()]}
    )
    state = orch.run()
    assert state.status == "running" and state.stage == "executing"
    assert store.read_model("spec.json", Spec).version == 1
    assert [t.id for t in store.read_model("tasks.json", TaskPlan).tasks] == ["T1", "T2"]


def test_ambiguous_requirement_pauses_before_any_planning(tmp_path, make_client):
    orch, store, provider = setup(
        tmp_path,
        make_client,
        {"requirements": [spec_json(open_questions=True)], "planner": [plan_json()]},
    )
    state = orch.run()
    assert state.status == "paused"
    req = orch.approvals.get(state.pending_approval_id)
    assert req.reason == "ambiguity" and "Q-1" in req.summary
    assert not (store.dir / "tasks.json").exists()
    assert [c.stage for c in provider.calls] == ["requirements"]  # the planner never ran


def test_human_answer_is_applied_by_requirements_and_reaches_the_planner(tmp_path, make_client):
    orch, store, provider = setup(
        tmp_path,
        make_client,
        {
            "requirements": [spec_json(open_questions=True), spec_json()],
            "planner": [json.dumps({**plan_dict(), "spec_version": 2})],
        },
    )
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "approve", comment="Q-1: use 302")
    state = orch.resume()
    assert state.stage == "executing"
    second = [c for c in provider.calls if c.stage == "requirements"][1]
    assert "Human decisions" in second.prompt and "use 302" in second.prompt
    planner_prompt = [c for c in provider.calls if c.stage == "planner"][0].prompt
    assert "use 302" in planner_prompt  # the decision travels in the spec itself


def test_low_confidence_spec_pauses(tmp_path, make_client):
    orch, _, _ = setup(
        tmp_path, make_client, {"requirements": [spec_json(confidence=0.4)], "planner": []}
    )
    state = orch.run()
    assert orch.approvals.get(state.pending_approval_id).reason == "low_confidence"


def test_scenario_is_set_by_the_harness_not_the_model(tmp_path, make_client):
    orch, store, _ = setup(
        tmp_path,
        make_client,
        {"requirements": [spec_json()], "planner": [plan_json()]},
        scenario="brownfield",  # the fixture spec says "greenfield"
    )
    orch.run()
    assert store.read_model("spec.json", Spec).scenario == "brownfield"


def test_plan_with_a_coverage_gap_is_repaired(tmp_path, make_client):
    orch, store, provider = setup(
        tmp_path,
        make_client,
        {"requirements": [spec_json()], "planner": [plan_json(cover_all=False), plan_json()]},
    )
    state = orch.run()
    assert state.stage == "executing"
    planner_calls = [c for c in provider.calls if c.stage == "planner"]
    assert len(planner_calls) == 2
    assert "AC-2 is not covered" in planner_calls[1].prompt
    events = store.audit().read()
    assert sum(e["event"] == "agent_repair" for e in events) == 1


def test_unfixable_output_raises_a_retries_gate_then_recovers_after_approval(
    tmp_path, make_client
):
    cfg = fixture_config(max_repairs=1)
    orch, store, provider = setup(
        tmp_path,
        make_client,
        {"requirements": ["garbage", "still garbage", spec_json()], "planner": [plan_json()]},
        cfg=cfg,
    )
    paused = orch.run()
    assert paused.status == "paused" and paused.paused_from == "specifying"
    assert orch.approvals.get(paused.pending_approval_id).reason == "retries_exhausted"
    assert len([c for c in provider.calls if c.stage == "requirements"]) == 2

    orch.approvals.decide(paused.pending_approval_id, "approve", comment="keep it simple")
    state = orch.resume()
    assert state.stage == "executing"  # the stage re-ran and the valid spec went through


def test_rejecting_the_spec_gate_bumps_the_spec_version(tmp_path, make_client):
    orch, store, provider = setup(
        tmp_path,
        make_client,
        {
            "requirements": [spec_json(open_questions=True), spec_json()],
            "planner": [json.dumps({**plan_dict(), "spec_version": 2})],
        },
    )
    paused = orch.run()
    orch.approvals.decide(paused.pending_approval_id, "reject", comment="rework the questions")
    state = orch.resume()
    assert state.stage == "executing"
    assert store.read_model("spec.json", Spec).version == 2
    assert store.read_model("tasks.json", TaskPlan).spec_version == 2
    second = [c for c in provider.calls if c.stage == "requirements"][1]
    assert "rework the questions" in second.prompt


def test_budget_exhaustion_mid_plan_becomes_a_budget_gate(tmp_path, make_client):
    cfg = fixture_config()
    cfg.stages["planner"].max_in = 1  # the first planner call spends it; a repair is then refused
    orch, _, _ = setup(
        tmp_path,
        make_client,
        {"requirements": [spec_json()], "planner": [plan_json(cover_all=False), plan_json()]},
        cfg=cfg,
    )
    state = orch.run()
    assert state.status == "paused" and state.paused_from == "planning"
    assert orch.approvals.get(state.pending_approval_id).reason == "budget"


def test_recorded_spec_phase_replays_with_no_provider(tmp_path, make_client):
    cache = tmp_path / "recording"
    orch, _, _ = setup(
        tmp_path,
        make_client,
        {"requirements": [spec_json()], "planner": [plan_json()]},
        mode="record",
        cache_dir=cache,
    )
    assert orch.run().stage == "executing"

    orch2, store2, _ = setup(
        tmp_path, make_client, {}, run_id="r2", mode="replay", cache_dir=cache
    )
    state = orch2.run()
    assert state.stage == "executing"
    assert store2.read_model("spec.json", Spec).version == 1
    calls = [e for e in store2.audit().read() if e["event"] == "llm_call"]
    assert calls and all(e["cached"] and e["cost_usd"] == 0.0 for e in calls)
