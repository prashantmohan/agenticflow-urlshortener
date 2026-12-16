"""T302 / OR-302, OR-303: concurrent branches, a deterministic join, and failure isolation."""

from __future__ import annotations

import json
import threading
import time

from agentflow.agents.coder import make_coder_handler
from agentflow.machine import Orchestrator
from agentflow.runstore import RunStore
from agentflow.schemas import Spec, TaskPlan
from tests.conftest import fixture_config
from tests.helpers import spec_dict

SCOPES = {"P1": "app/a.py", "P2": "app/b.py", "P3": "app/c.py"}


def plan(**over):
    tasks = [
        {"id": "P1", "title": "a", "file_scope": ["app/a.py"], "satisfies": ["AC-1"]},
        {"id": "P2", "title": "b", "file_scope": ["app/b.py"], "satisfies": ["AC-2"]},
        {"id": "P3", "title": "c", "file_scope": ["app/c.py"], "depends_on": ["P1", "P2"]},
    ]
    return {"spec_version": 1, "tasks": tasks, **over}


def task_of(req):
    return next(t for t in SCOPES if f"TASK_ID: {t}" in req.prompt)


def setup(tmp_path, make_client, responder, cfg=None):
    store = RunStore(tmp_path / "runs", "r1")
    store.create("greenfield", "Build.")
    store.write_model("spec.json", Spec.model_validate(spec_dict()))
    store.write_model("tasks.json", TaskPlan.model_validate(plan()))
    state = store.load()
    state.stage = "executing"
    store.save(state)
    cfg = cfg or fixture_config()
    client, provider, cfg = make_client(responder, cfg=cfg, audit_path=store.dir / "client.jsonl")
    orch = Orchestrator(store, {"executing": make_coder_handler(client)}, cfg, until="verifying")
    return orch, store, provider


def ok(req):
    t = task_of(req)
    return json.dumps({"files": [{"path": SCOPES[t], "content": f"# {t}\n"}]})


def events(store, kind):
    return [e for e in store.audit().read() if e["event"] == kind]


def test_independent_branches_run_at_the_same_time(tmp_path, make_client):
    active, peak, lock = 0, 0, threading.Lock()

    def slow(req):
        nonlocal active, peak
        if task_of(req) != "P3":
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.4)
            with lock:
                active -= 1
        return ok(req)

    orch, store, _ = setup(tmp_path, make_client, slow)
    started = time.perf_counter()
    state = orch.run()
    elapsed = time.perf_counter() - started
    assert state.stage == "verifying"
    assert peak == 2  # P1 and P2 overlapped
    assert elapsed < 0.7  # two 0.4 s branches took about one
    joined = events(store, "parallel_group_joined")
    assert len(joined) == 1 and joined[0]["tasks"] == ["P1", "P2"]
    assert joined[0]["branch_ms"] > joined[0]["wall_ms"] * 1.5


def test_the_dependent_task_waits_for_the_join(tmp_path, make_client):
    order: list[str] = []

    def responder(req):
        order.append(task_of(req))
        return ok(req)

    orch, store, _ = setup(tmp_path, make_client, responder)
    orch.run()
    assert order[-1] == "P3" and set(order[:2]) == {"P1", "P2"}
    applied = [e["task_id"] for e in events(store, "task_applied")]
    assert applied == ["P1", "P2", "P3"]  # plan order, whatever order the branches finished in


def test_result_equals_a_one_at_a_time_run(tmp_path, make_client):
    orch, store, _ = setup(tmp_path, make_client, ok)
    orch.run()
    parallel = {p.name: p.read_text() for p in (store.dir / "workspace" / "app").iterdir()}
    serial_dir = tmp_path / "serial"
    serial_dir.mkdir()
    orch2, store2, _ = setup(serial_dir, make_client, ok, cfg=fixture_config(max_parallel=1))
    orch2.run()
    serial = {p.name: p.read_text() for p in (store2.dir / "workspace" / "app").iterdir()}
    assert parallel == serial and not events(store2, "parallel_group_joined")


def test_join_order_is_deterministic_even_when_a_later_branch_finishes_first(tmp_path, make_client):
    def responder(req):
        if task_of(req) == "P1":
            time.sleep(0.3)  # P1 finishes last
        return ok(req)

    orch, store, _ = setup(tmp_path, make_client, responder)
    orch.run()
    assert [e["task_id"] for e in events(store, "task_applied")] == ["P1", "P2", "P3"]
    diffs = sorted(p.name for p in (store.dir / "diffs").iterdir())
    assert diffs == ["P1.diff", "P2.diff", "P3.diff"]


def test_a_failed_branch_does_not_block_its_sibling(tmp_path, make_client):
    def responder(req):
        if task_of(req) == "P1":
            return json.dumps(
                {"files": [{"path": "app/secret.py", "content": "x"}]}
            )  # out of scope
        return ok(req)

    orch, store, _ = setup(tmp_path, make_client, responder, cfg=fixture_config(max_repairs=0))
    state = orch.run()
    plan_now = store.read_model("tasks.json", TaskPlan)
    status = {t.id: (t.status, t.attempts) for t in plan_now.tasks}
    assert status["P2"][0] == "done"  # the sibling was applied
    assert status["P1"][0] != "done"
    assert status["P3"][0] != "done"  # blocked: P1 never finished
    assert (store.dir / "workspace" / "app" / "b.py").exists()
    assert not (store.dir / "workspace" / "app" / "secret.py").exists()
    assert state.status == "paused"  # P1 exhausted its attempts, a human decides
    failed = events(store, "task_attempt_failed")
    assert {e["task_id"] for e in failed} == {"P1"} and len(failed) >= 3
    joined = events(store, "parallel_group_joined")[0]
    assert joined["applied"] == ["P2"] and joined["failed"] == ["P1"]


def test_max_parallel_caps_the_group(tmp_path, make_client):
    orch, store, _ = setup(tmp_path, make_client, ok, cfg=fixture_config(max_parallel=2))
    orch.run()
    assert len(events(store, "parallel_group_joined")) == 1  # P1+P2 fit in 2


def test_a_risky_branch_is_held_while_its_sibling_is_applied(tmp_path, make_client):
    scopes = {"M1": "migrations/001_x.sql", "M2": "app/b.py"}

    def responder(req):
        t = "M1" if "TASK_ID: M1" in req.prompt else "M2"
        return json.dumps(
            {
                "files": [
                    {
                        "path": scopes[t],
                        "content": "ALTER TABLE t ADD c TEXT;\n" if t == "M1" else "x = 1\n",
                    }
                ]
            }
        )

    store = RunStore(tmp_path / "runs", "r1")
    store.create("greenfield", "Build.")
    store.write_model("spec.json", Spec.model_validate(spec_dict()))
    store.write_model(
        "tasks.json",
        TaskPlan.model_validate(
            {
                "spec_version": 1,
                "tasks": [
                    {"id": "M1", "title": "m", "file_scope": ["migrations/001_x.sql"]},
                    {"id": "M2", "title": "b", "file_scope": ["app/b.py"]},
                ],
            }
        ),
    )
    state = store.load()
    state.stage = "executing"
    store.save(state)
    cfg = fixture_config()
    client, _, cfg = make_client(responder, cfg=cfg, audit_path=store.dir / "client.jsonl")
    orch = Orchestrator(store, {"executing": make_coder_handler(client)}, cfg, until="verifying")
    state = orch.run()
    assert state.status == "paused"
    assert (store.dir / "pending_M1.json").exists()
    assert not (store.dir / "workspace" / "migrations").exists()  # held, not written
    assert (store.dir / "workspace" / "app" / "b.py").exists()  # the sibling went ahead
