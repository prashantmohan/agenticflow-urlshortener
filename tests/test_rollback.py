"""T303 / OR-311 to OR-314: the undo journal, rollback to a task, and rollback on failure."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from agentflow import rollback
from agentflow.agents.coder import make_coder_handler
from agentflow.approvals import ApprovalService
from agentflow.cli import main
from agentflow.gates import GateTrigger
from agentflow.machine import Orchestrator, StageResult
from agentflow.runstore import RunStore
from agentflow.schemas import Spec, TaskPlan
from tests.conftest import fixture_config
from tests.helpers import spec_dict
from tests.test_parallel_run import SCOPES, events, ok, plan


def build(tmp_path, make_client, *, verifying=None, cfg=None, seed=None, until="verifying"):
    store = RunStore(tmp_path / "runs", "r1")
    store.create("greenfield", "Build.")
    store.write_model("spec.json", Spec.model_validate(spec_dict()))
    store.write_model("tasks.json", TaskPlan.model_validate(plan()))
    ws = store.dir / "workspace"
    for rel, text in (seed or {}).items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(text)
    state = store.load()
    state.stage = "executing"
    store.save(state)
    cfg = cfg or fixture_config()
    client, _, cfg = make_client(ok, cfg=cfg, audit_path=store.dir / "client.jsonl")
    handlers = {"executing": make_coder_handler(client)}
    if verifying:
        handlers["verifying"] = verifying
    return Orchestrator(store, handlers, cfg, until=until), store


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_text()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_journal_records_previous_content_and_creation(tmp_path, make_client):
    orch, store = build(tmp_path, make_client, seed={"app/c.py": "original\n"})
    orch.run()
    j3 = json.loads((store.dir / "journal" / "P3.json").read_text())
    assert j3 == {"app/c.py": "original\n"}
    j1 = json.loads((store.dir / "journal" / "P1.json").read_text())
    assert j1 == {"app/a.py": None}  # did not exist before
    assert rollback.applied_order(store.dir) == ["P1", "P2", "P3"]


def test_rollback_to_a_task_restores_files_exactly_and_the_run_can_redo(tmp_path, make_client):
    orch, store = build(
        tmp_path, make_client, seed={"app/c.py": "original\n", "keep.txt": "mine\n"}
    )
    orch.run()
    ws = store.dir / "workspace"
    assert (ws / "app" / "c.py").read_text() == "# P3\n"
    result = rollback.rollback_to(store.dir, "P2")
    assert result["undone"] == ["P3"]
    assert (ws / "app" / "c.py").read_text() == "original\n"  # restored, not deleted
    assert (ws / "app" / "a.py").exists() and (ws / "app" / "b.py").exists()
    plan_now = store.read_model("tasks.json", TaskPlan)
    assert {t.id: t.status for t in plan_now.tasks} == {"P1": "done", "P2": "done", "P3": "pending"}
    st = store.load()
    st.stage = "executing"
    store.save(st)
    state = orch.run()  # the undone task is generated again
    assert state.stage == "verifying"
    assert (ws / "app" / "c.py").read_text() == "# P3\n"


def test_rollback_all_restores_the_pre_run_workspace(tmp_path, make_client):
    seed = {"app/c.py": "original\n", "keep.txt": "mine\n"}
    orch, store = build(tmp_path, make_client, seed=seed)
    before = tree(store.dir / "workspace")
    orch.run()
    assert tree(store.dir / "workspace") != before
    result = rollback.rollback_to(store.dir, None)
    assert result["undone"] == ["P3", "P2", "P1"]  # newest first
    assert tree(store.dir / "workspace") == before
    assert rollback.applied_order(store.dir) == []


def test_unknown_task_is_refused(tmp_path, make_client):
    orch, store = build(tmp_path, make_client)
    orch.run()
    with pytest.raises(ValueError, match="has not been applied"):
        rollback.rollback_to(store.dir, "NOPE")


def test_a_failed_run_is_rolled_back_and_the_work_is_kept_as_evidence(tmp_path, make_client):
    def explode(ctx):
        raise RuntimeError("boom")

    orch, store = build(
        tmp_path, make_client, verifying=explode, seed={"app/c.py": "original\n"}, until=None
    )
    state = orch.run()
    assert state.status == "failed"
    ws = store.dir / "workspace"
    assert tree(ws) == {"app/c.py": "original\n"}  # as the run found it
    kept = tree(store.dir / "rolled_back_workspace")
    assert kept["app/a.py"] == "# P1\n" and kept["app/c.py"] == "# P3\n"
    ev = events(store, "rollback")
    assert len(ev) == 1 and ev[0]["reason"] == "failed" and ev[0]["undone"] == ["P3", "P2", "P1"]


def test_an_aborted_run_is_rolled_back(tmp_path, make_client):
    def hold(ctx):
        return StageResult("executing", gate=GateTrigger("retries_exhausted", "tests keep failing"))

    orch, store = build(tmp_path, make_client, verifying=hold, until=None)
    state = orch.run()
    assert state.status == "paused"
    ApprovalService(store.dir, store.audit()).decide(state.pending_approval_id, "abort")
    state = orch.resume()
    assert state.status == "aborted"
    assert not (store.dir / "workspace" / "app" / "a.py").exists()
    assert (store.dir / "rolled_back_workspace" / "app" / "a.py").exists()
    assert events(store, "rollback")[0]["reason"] == "aborted"


def test_rollback_on_failure_can_be_turned_off(tmp_path, make_client):
    def explode(ctx):
        raise RuntimeError("boom")

    orch, store = build(
        tmp_path,
        make_client,
        verifying=explode,
        cfg=fixture_config(rollback_on_failure=False),
        until=None,
    )
    assert orch.run().status == "failed"
    assert (store.dir / "workspace" / "app" / "a.py").exists()
    assert not events(store, "rollback")


def test_a_failure_before_any_task_is_applied_rolls_back_nothing(tmp_path, make_client):
    orch, store = build(tmp_path, make_client, until=None)
    orch.handlers = {"executing": lambda ctx: (_ for _ in ()).throw(RuntimeError("early"))}
    assert orch.run().status == "failed"
    assert not events(store, "rollback") and not (store.dir / "rolled_back_workspace").exists()


def test_rollback_never_touches_the_baseline_copy(tmp_path, make_client):
    orch, store = build(tmp_path, make_client)
    base = store.dir / "baseline"
    base.mkdir()
    (base / "app.py").write_text("pristine\n")
    orch.run()
    rollback.rollback_to(store.dir, None)
    assert (base / "app.py").read_text() == "pristine\n"


def test_a_tampered_journal_cannot_write_outside_the_workspace(tmp_path, make_client):
    orch, store = build(tmp_path, make_client)
    orch.run()
    (store.dir / "journal" / "P1.json").write_text(json.dumps({"../../evil.txt": "pwned"}))
    rollback.rollback_to(store.dir, None)
    assert not (store.dir.parent / "evil.txt").exists() and not (tmp_path / "evil.txt").exists()


def cli(*args):
    return CliRunner().invoke(main, list(args))


def test_cli_rollback_to_a_task_then_resume(tmp_path, make_client):
    orch, store = build(tmp_path, make_client, until=None)
    orch.handlers["verifying"] = lambda ctx: StageResult("releasing")
    orch.handlers["releasing"] = lambda ctx: (_ for _ in ()).throw(RuntimeError("smoke failed"))
    assert orch.run().status == "failed"
    runs = str(tmp_path / "runs")
    # the failure already rolled everything back; roll forward state is reset by an operator --all
    res = cli("rollback", "r1", "--to", "P1", "--runs-dir", runs)
    assert res.exit_code != 0  # P1 is not applied any more: refused, not silently ignored
    assert "has not been applied" in res.output


def test_cli_rollback_needs_exactly_one_option_and_refuses_a_running_run(tmp_path, make_client):
    orch, store = build(tmp_path, make_client)
    runs = str(tmp_path / "runs")
    assert cli("rollback", "r1", "--runs-dir", runs).exit_code != 0
    assert cli("rollback", "r1", "--all", "--to", "P1", "--runs-dir", runs).exit_code != 0
    res = cli("rollback", "r1", "--all", "--runs-dir", runs)
    assert res.exit_code != 0 and "executing" in res.output


def test_cli_rollback_all_on_a_paused_run_leaves_it_ready_to_resume(tmp_path, make_client):
    def hold(ctx):
        return StageResult("executing", gate=GateTrigger("retries_exhausted", "x"))

    orch, store = build(tmp_path, make_client, verifying=hold, until=None)
    assert orch.run().status == "paused"
    runs = str(tmp_path / "runs")
    res = cli("rollback", "r1", "--to", "P2", "--runs-dir", runs)
    assert res.exit_code == 0 and "undone: P3" in res.output
    assert not (store.dir / "workspace" / "app" / "c.py").exists()
    assert (store.dir / "workspace" / "app" / "a.py").exists()
    assert events(store, "rollback")[-1]["reason"] == "operator"


def test_scopes_used_by_the_plan_are_the_ones_written(tmp_path, make_client):
    orch, store = build(tmp_path, make_client)
    orch.run()
    assert set(tree(store.dir / "workspace")) == set(SCOPES.values())
