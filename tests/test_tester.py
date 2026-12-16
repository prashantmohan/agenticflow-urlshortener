"""T15 / OR-16: pytest, ruff and coverage results become a verdict that drives the retries."""

from __future__ import annotations

import json
import shutil

import pytest

from agentflow.agents.tester import make_tester_handler, parse_pytest, run_checks
from agentflow.approvals import ApprovalService
from agentflow.machine import Orchestrator
from agentflow.runstore import RunStore
from agentflow.schemas import Spec, TaskPlan
from tests.conftest import fixture_config
from tests.helpers import plan_dict, spec_dict


def test_parse_pytest_counts_and_failing_files():
    out = (
        "FAILED tests/test_links.py::test_a - assert 1 == 2\n"
        "ERROR tests/test_redirect.py::test_b\n"
        "1 failed, 3 passed, 1 error in 0.2s"
    )
    info = parse_pytest(out)
    assert (info["passed"], info["failed"], info["errors"]) == (3, 1, 1)
    assert info["failing_files"] == ["tests/test_links.py", "tests/test_redirect.py"]


def write(ws, name, text):
    (ws / name).parent.mkdir(parents=True, exist_ok=True)
    (ws / name).write_text(text)


def by_name(results):
    return {r.name: r for r in results}


def test_passing_workspace_passes_and_unmeasured_checks_are_reported_skipped(tmp_path):
    write(tmp_path, "tests/test_ok.py", "def test_ok():\n    assert True\n")
    res = by_name(run_checks(tmp_path, 60))
    assert res["pytest"].status == "passed" and "1 passed" in res["pytest"].detail
    assert res["coverage"].status == "skipped"


def test_failing_test_fails_the_verdict(tmp_path):
    write(tmp_path, "tests/test_bad.py", "def test_bad():\n    assert 1 == 2\n")
    assert by_name(run_checks(tmp_path, 60))["pytest"].status == "failed"


def test_no_tests_is_a_failure_not_a_pass(tmp_path):
    write(tmp_path, "app.py", "x = 1\n")
    res = by_name(run_checks(tmp_path, 60))["pytest"]
    assert res.status == "failed" and "no tests ran" in res.detail


@pytest.mark.skipif(not shutil.which("ruff"), reason="ruff not installed")
def test_lint_errors_fail_even_when_tests_pass(tmp_path):
    write(tmp_path, "tests/test_ok.py", "import os\n\n\ndef test_ok():\n    assert True\n")
    assert by_name(run_checks(tmp_path, 60))["ruff"].status == "failed"


def test_timeout_is_a_failure(tmp_path):
    write(tmp_path, "tests/test_slow.py", "import time\n\n\ndef test_s():\n    time.sleep(5)\n")
    assert by_name(run_checks(tmp_path, 1))["pytest"].status == "failed"


def make_run(tmp_path, make_client, test_body):
    store = RunStore(tmp_path / "runs", "r1")
    store.create("greenfield", "Build.")
    store.write_model("spec.json", Spec.model_validate(spec_dict()))
    plan = TaskPlan.model_validate(plan_dict())
    for t in plan.tasks:
        t.status = "done"
    store.write_model("tasks.json", plan)
    write(store.dir / "workspace", "tests/test_links.py", test_body)
    state = store.load()
    state.stage = "verifying"
    store.save(state)
    client, _, cfg = make_client({}, cfg=fixture_config())
    handler = make_tester_handler()
    return Orchestrator(store, {"verifying": handler}, cfg, until="executing"), store


def test_pass_moves_to_releasing(tmp_path, make_client):
    orch, store = make_run(tmp_path, make_client, "def test_a():\n    assert True\n")
    orch.until = "releasing"
    state = orch.run()
    assert state.stage == "releasing"
    assert json.loads((store.dir / "tester.json").read_text())["verdict"] == "pass"


def test_failure_sends_the_blamed_task_back_with_the_test_output(tmp_path, make_client):
    orch, store = make_run(tmp_path, make_client, "def test_a():\n    assert 1 == 2\n")
    state = orch.run()
    assert state.stage == "executing"
    plan = store.read_model("tasks.json", TaskPlan)
    t1 = plan.tasks[0]
    assert (t1.status, t1.attempts) == ("pending", 1)  # tests/test_links.py is in T1's scope
    assert "assert 1 == 2" in state.data["fix_feedback"]["T1"]


def test_repeated_failures_exhaust_the_budget_and_gate(tmp_path, make_client):
    orch, store = make_run(tmp_path, make_client, "def test_a():\n    assert 1 == 2\n")
    orch.config.max_fix_attempts = 1
    state = orch.run()
    assert state.status == "paused"
    req = ApprovalService(store.dir, store.audit()).get(state.pending_approval_id)
    assert req.reason == "retries_exhausted"
