"""T14 / OR-15: the Coder applies in-scope work, rejects out-of-scope work, gates risky work."""

from __future__ import annotations

import json

from agentflow.agents.coder import make_coder_handler
from agentflow.approvals import ApprovalService
from agentflow.machine import Orchestrator
from agentflow.runstore import RunStore
from agentflow.schemas import Spec, TaskPlan
from tests.conftest import fixture_config
from tests.helpers import plan_dict, spec_dict


def files_json(*paths: str, content: str = "x = 1\n") -> str:
    return json.dumps({"files": [{"path": p, "content": content} for p in paths]})


def setup(tmp_path, make_client, responder, *, plan=None, cfg=None):
    store = RunStore(tmp_path / "runs", "r1")
    store.create("greenfield", "Build a shortener.")
    store.write_model("spec.json", Spec.model_validate(spec_dict()))
    store.write_model("tasks.json", TaskPlan.model_validate(plan or plan_dict()))
    state = store.load()
    state.stage = "executing"
    store.save(state)
    cfg = cfg or fixture_config()
    client, provider, cfg = make_client(responder, cfg=cfg, audit_path=store.dir / "client.jsonl")
    orch = Orchestrator(store, {"executing": make_coder_handler(client)}, cfg, until="verifying")
    return orch, store, provider


def good(req):
    task = "T1" if "TASK_ID: T1" in req.prompt else "T2"
    paths = {"T1": ["app/links.py", "tests/test_links.py"], "T2": ["app/redirect.py"]}[task]
    return files_json(*paths)


def test_in_scope_output_is_applied_with_a_diff_and_tasks_marked_done(tmp_path, make_client):
    orch, store, _ = setup(tmp_path, make_client, good)
    state = orch.run()
    assert state.status == "running" and state.stage == "verifying"
    assert (store.dir / "workspace" / "app" / "links.py").read_text() == "x = 1\n"
    assert "+x = 1" in (store.dir / "diffs" / "T1.diff").read_text()
    plan = store.read_model("tasks.json", TaskPlan)
    assert all(t.status == "done" for t in plan.tasks)


def test_tasks_run_in_dependency_order(tmp_path, make_client):
    seen: list[str] = []

    def responder(req):
        seen.append("T1" if "TASK_ID: T1" in req.prompt else "T2")
        return good(req)

    orch, _, _ = setup(tmp_path, make_client, responder)
    orch.run()
    assert seen == ["T1", "T2"]


def test_out_of_scope_output_is_rejected_written_nowhere_and_counted(tmp_path, make_client):
    orch, store, provider = setup(
        tmp_path,
        make_client,
        lambda r: files_json("app/secret.py"),
        cfg=fixture_config(max_repairs=0),
    )
    state = orch.run()
    # three failed attempts exhaust the budget, then a human gate
    assert state.status == "paused"
    req = ApprovalService(store.dir, store.audit()).get(state.pending_approval_id)
    assert req.reason == "retries_exhausted" and req.task_id == "T1"
    assert not (store.dir / "workspace").exists()
    assert len(provider.calls) == 3


def test_traversal_and_absolute_paths_are_rejected(tmp_path, make_client):
    for bad in ("../escape.py", "/etc/passwd"):
        orch, store, _ = setup(
            tmp_path / bad.replace("/", "_").replace(".", "_"),
            make_client,
            lambda r, bad=bad: files_json(bad),
            cfg=fixture_config(max_repairs=0),
        )
        assert orch.run().status == "paused"
        assert not (tmp_path / "escape.py").exists()


def test_a_repair_after_a_scope_violation_can_succeed(tmp_path, make_client):
    calls = {"n": 0}

    def responder(req):
        calls["n"] += 1
        return files_json("app/nope.py") if calls["n"] == 1 else good(req)

    orch, store, _ = setup(tmp_path, make_client, responder)
    assert orch.run().stage == "verifying"
    assert "outside the task's file scope" in json.dumps(store.audit().read())


def test_risky_path_is_held_for_a_human_and_applied_without_a_second_model_call(
    tmp_path, make_client
):
    plan = plan_dict()
    plan["tasks"][0]["file_scope"] = ["migrations/001.sql", "tests/test_links.py"]

    def responder(req):
        return files_json("migrations/001.sql") if "TASK_ID: T1" in req.prompt else good(req)

    orch, store, provider = setup(tmp_path, make_client, responder, plan=plan)
    state = orch.run()
    assert state.status == "paused"
    assert not (store.dir / "workspace" / "migrations").exists()  # held, not applied
    calls_before = len(provider.calls)
    approvals = ApprovalService(store.dir, store.audit())
    approvals.decide(state.pending_approval_id, "approve")
    state = orch.resume()
    assert (store.dir / "workspace" / "migrations" / "001.sql").exists()
    assert len(provider.calls) == calls_before + 1  # only T2 needed a call
    assert state.status == "running"


def test_rejecting_a_risky_change_discards_it_and_asks_again(tmp_path, make_client):
    plan = plan_dict()
    plan["tasks"][0]["file_scope"] = ["migrations/001.sql", "app/links.py"]
    outputs = iter([files_json("migrations/001.sql"), files_json("app/links.py")])

    def responder(req):
        return next(outputs) if "TASK_ID: T1" in req.prompt else good(req)

    orch, store, _ = setup(tmp_path, make_client, responder, plan=plan)
    state = orch.run()
    ApprovalService(store.dir, store.audit()).decide(
        state.pending_approval_id, "reject", comment="use app code instead"
    )
    state = orch.resume()
    ws = store.dir / "workspace"
    assert not (ws / "migrations").exists() and (ws / "app" / "links.py").exists()
    assert state.status == "running"
