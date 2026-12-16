"""T104 / OR-102: the agents see the baseline; T107 / OR-116: the offline provider serves it."""

from __future__ import annotations

import json
from pathlib import Path

from agentflow.llm.base import LLMRequest
from agentflow.offline import DEFAULT_BUNDLE, OfflineProvider
from agentflow.schemas import Spec, TaskPlan, plan_coverage_errors

SEEDED = "Files:\n- app/store.py\n\nBaseline tests (1):\n- tests/test_store.py::test_x"


def req(stage: str, scenario: str, extra: str = "") -> LLMRequest:
    return LLMRequest(
        stage=stage, system="", prompt=f"## Scenario\n{scenario}{extra}", model="offline"
    )


def test_offline_serves_a_brownfield_delta_spec_and_plan():
    p = OfflineProvider()
    spec = Spec.model_validate_json(p.complete(req("requirements", "brownfield")).text)
    plan = TaskPlan.model_validate_json(p.complete(req("planner", "brownfield")).text)
    assert spec.scenario == "brownfield" and plan_coverage_errors(spec, plan) == []
    assert [t.id for t in plan.tasks][0] == "B1"


def test_greenfield_requests_still_get_the_greenfield_bundle():
    p = OfflineProvider()
    spec = Spec.model_validate_json(p.complete(req("requirements", "greenfield")).text)
    assert spec.scenario == "greenfield"


def test_brownfield_coder_files_overlay_the_baseline():
    p = OfflineProvider()
    out = json.loads(
        p.complete(
            LLMRequest(stage="coder", system="", prompt="TASK_ID: B1\n", model="offline")
        ).text
    )
    assert {f["path"] for f in out["files"]} == {
        "migrations/001_add_title.sql",
        "app/migrate.py",
        "tests/test_migrate.py",
    }


def test_every_brownfield_task_file_exists_and_scopes_do_not_touch_baseline_tests():
    plan = json.loads((DEFAULT_BUNDLE / "brownfield" / "bundle.json").read_text())["plan"]
    baseline_tests = {p.name for p in (DEFAULT_BUNDLE / "product" / "tests").glob("test_*.py")}
    for t in plan["tasks"]:
        for rel in t["file_scope"]:
            assert (DEFAULT_BUNDLE / "brownfield" / "product" / rel).is_file(), rel
            if rel.startswith("tests/"):
                assert Path(rel).name not in baseline_tests, rel


def test_the_handlers_put_the_baseline_in_both_prompts(tmp_path):
    from agentflow.agents.handlers import _baseline_block
    from agentflow.runstore import RunStore

    class Ctx:
        store = RunStore(tmp_path, "r")

    assert _baseline_block(Ctx()) == ""  # type: ignore[arg-type]
    Ctx.store.dir.mkdir(parents=True)
    (Ctx.store.dir / "baseline_summary.txt").write_text(SEEDED)
    block = _baseline_block(Ctx())  # type: ignore[arg-type]
    assert "app/store.py" in block and "tests/test_store.py::test_x" in block


def test_every_overlay_file_is_covered_by_some_brownfield_task():
    root = DEFAULT_BUNDLE / "brownfield"
    plan = json.loads((root / "bundle.json").read_text())["plan"]
    covered = {p for t in plan["tasks"] for p in t["file_scope"]}
    skip = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
    shipped = {
        str(p.relative_to(root / "product"))
        for p in (root / "product").rglob("*")
        if p.is_file() and not (skip & set(p.parts)) and p.suffix != ".pyc"
    }
    assert shipped == covered
