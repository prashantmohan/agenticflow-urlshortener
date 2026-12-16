"""T203 / OR-203, OR-205: the run waits, takes the answers, revises, and stops after two rounds."""

import json

from agentflow.agents import build_handlers
from agentflow.machine import Orchestrator
from agentflow.runstore import RunStore
from agentflow.schemas import Spec
from tests.conftest import fixture_config
from tests.helpers import plan_dict, spec_dict


def ambiguous(version_questions=("Q-1",), conflict=True):
    d = spec_dict(open_questions=True)
    d["scenario"] = "ambiguous"
    d["open_questions"] = [dict(q, id=i) for i in version_questions for q in d["open_questions"]]
    if conflict:
        d["conflicts"] = [{"id": "C-1", "statement": "x vs y", "recommended_default": "x"}]
    return json.dumps(d)


def resolved():
    d = spec_dict()
    d["scenario"] = "ambiguous"
    return json.dumps(d)


def start(tmp_path, make_client, reqs):
    store = RunStore(tmp_path / "runs", "r1")
    store.create("ambiguous", "Make it safe and enterprise-ready.")
    client, provider, cfg = make_client(
        {"requirements": reqs, "planner": [json.dumps({**plan_dict(), "spec_version": 2})]},
        cfg=fixture_config(),
        audit_path=store.dir / "audit.jsonl",
    )
    return Orchestrator(store, build_handlers(client), cfg, until="executing"), store, provider


def decide(orch, state, decision="approve", comment=""):
    orch.approvals.decide(state.pending_approval_id, decision, comment=comment, decided_by="t")
    return orch.resume()


def test_nothing_is_planned_or_built_while_questions_are_open(tmp_path, make_client):
    orch, store, provider = start(tmp_path, make_client, [ambiguous(), resolved()])
    state = orch.run()
    assert state.status == "paused" and state.stage == "spec_gate"
    assert not (store.dir / "tasks.json").exists() and not (store.dir / "workspace").exists()
    assert [c.stage for c in provider.calls] == ["requirements"]


def test_answers_revise_the_spec_and_the_run_continues_to_planning(tmp_path, make_client):
    orch, store, provider = start(tmp_path, make_client, [ambiguous(), resolved()])
    state = decide(orch, orch.run(), comment="Q-1: 301")
    assert state.stage == "executing"
    spec = store.read_model("spec.json", Spec)
    assert spec.version == 2 and spec.open_questions == [] and spec.conflicts == []
    by_id = {d.id: d for d in spec.decisions}
    assert by_id["Q-1"].source == "human" and by_id["Q-1"].answer == "301"
    assert by_id["C-1"].source == "default"
    answers = json.loads((store.dir / "answers.json").read_text())
    assert answers[0]["round"] == 1
    sent = [c.prompt for c in provider.calls if c.stage == "requirements"][1]
    assert "Human decisions" in sent and "Q-1 [human]" in sent
    events = [e for e in store.audit().read() if e["event"] == "clarification_answered"]
    assert events and events[0]["human"] == 1 and events[0]["defaulted"] == 1


def test_approving_with_no_comment_accepts_all_defaults(tmp_path, make_client):
    orch, store, _ = start(tmp_path, make_client, [ambiguous(), resolved()])
    decide(orch, orch.run())
    assert {d.source for d in store.read_model("spec.json", Spec).decisions} == {"default"}


def test_questions_that_keep_coming_stop_the_run_after_two_rounds(tmp_path, make_client):
    orch, store, _ = start(
        tmp_path, make_client, [ambiguous(("Q-1",)), ambiguous(("Q-2",)), ambiguous(("Q-3",))]
    )
    state = decide(orch, orch.run())  # round 1: new question Q-2 appears
    assert state.status == "paused"
    state = decide(orch, state)  # round 2: new question Q-3 appears
    assert state.status == "paused"
    req = orch.approvals.get(state.pending_approval_id)
    assert req.reason == "retries_exhausted" and "still ambiguous" in req.summary


def test_the_ambiguity_gate_is_never_auto_approved(tmp_path, make_client):
    orch, store, _ = start(tmp_path, make_client, [ambiguous(), resolved()])
    orch.config.auto_approve = ["ambiguity", "low_confidence"]
    assert orch.run().status == "paused"
