"""T204: the offline ambiguous bundle is valid, consistent and covers the product overlay."""

from __future__ import annotations

import json
from pathlib import Path

from agentflow.llm.base import LLMRequest
from agentflow.offline import DEFAULT_BUNDLE, OfflineProvider, merged_baseline
from agentflow.schemas import Spec, TaskPlan, plan_coverage_errors

AMB = DEFAULT_BUNDLE / "ambiguous"
SKIP = {"__pycache__", ".pytest_cache", ".ruff_cache"}


def req(stage: str, prompt: str) -> LLMRequest:
    return LLMRequest(
        stage=stage, model="offline", system="s", prompt=prompt, max_output_tokens=100
    )


def bundle() -> dict:
    return json.loads((AMB / "bundle.json").read_text(encoding="utf-8"))


def test_first_pass_asks_three_to_seven_questions_and_names_a_conflict():
    spec = Spec(**bundle()["spec"])
    assert 3 <= len(spec.open_questions) <= 7 and len(spec.conflicts) >= 1
    for q in spec.open_questions:
        assert len(q.options) >= 2 and q.recommended_default in q.options and q.blocks
    for c in spec.conflicts:
        assert c.recommended_default in c.options


def test_resolved_spec_has_nothing_left_to_ask_and_the_plan_covers_it():
    b = bundle()
    spec = Spec(**b["revised_spec"])
    assert not spec.open_questions and not spec.conflicts
    spec.version = 2
    assert plan_coverage_errors(spec, TaskPlan(**b["plan"])) == []


def test_every_overlay_file_belongs_to_exactly_one_task():
    scoped = [f for t in bundle()["plan"]["tasks"] for f in t["file_scope"]]
    assert len(scoped) == len(set(scoped))
    on_disk = {
        p.relative_to(AMB / "product").as_posix()
        for p in (AMB / "product").rglob("*")
        if p.is_file() and not (SKIP & set(p.parts)) and p.suffix != ".pyc"
    }
    assert on_disk == set(scoped)


def test_provider_switches_on_human_decisions_and_serves_task_files():
    p = OfflineProvider()
    first = json.loads(p.complete(req("requirements", "## Scenario\nambiguous\n")).text)
    assert first["open_questions"] and first["conflicts"]
    decided = "## Scenario\nambiguous\n\n## Human decisions (apply them)\n- Q-1 [human] x => y"
    second = json.loads(p.complete(req("requirements", decided)).text)
    assert second["open_questions"] == [] and second["conflicts"] == []
    plan = json.loads(p.complete(req("planner", "## Scenario\nambiguous\n")).text)
    assert [t["id"] for t in plan["tasks"]] == ["A1", "A2", "A3", "A4"]
    out = json.loads(p.complete(req("coder", "TASK_ID: A1\n")).text)
    assert [f["path"] for f in out["files"]] == ["app/accounts.py"]
    assert "scrypt" in out["files"][0]["content"]


def test_other_scenarios_are_unchanged():
    p = OfflineProvider()
    brown = json.loads(p.complete(req("requirements", "## Scenario\nbrownfield\n")).text)
    green = json.loads(p.complete(req("requirements", "## Scenario\ngreenfield\n")).text)
    assert brown["scenario"] == "brownfield" and green["scenario"] != "ambiguous"


def test_merged_baseline_is_the_v2_shortener(tmp_path: Path):
    dest = merged_baseline(tmp_path / "p")
    assert (dest / "app" / "shard.py").exists() and (dest / "migrations").is_dir()
    assert not (dest / "app" / "portal.py").exists()
