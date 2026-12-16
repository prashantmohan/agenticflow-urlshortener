"""T18 / OR-21: the keyless offline provider and how it is selected."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from agentflow.cli import main
from agentflow.config import Config, load_config
from agentflow.llm import ProviderError
from agentflow.llm.base import LLMRequest
from agentflow.llm.providers import make_provider
from agentflow.offline import OfflineProvider
from agentflow.schemas import Spec, TaskPlan, plan_coverage_errors


def req(stage: str, prompt: str = "x") -> LLMRequest:
    return LLMRequest(stage=stage, model="m", system="s", prompt=prompt, max_output_tokens=100)


def test_serves_a_valid_spec_and_a_plan_that_covers_it():
    prov = OfflineProvider()
    spec = Spec.model_validate_json(prov.complete(req("requirements")).text)
    plan = TaskPlan.model_validate_json(prov.complete(req("planner")).text)
    assert spec.open_questions == [] and "offline" in spec.summary
    assert plan_coverage_errors(spec, plan) == []


def test_coder_serves_each_tasks_files_inside_its_scope():
    prov = OfflineProvider()
    for task in prov.tasks.values():
        out = json.loads(prov.complete(req("coder", f"TASK_ID: {task['id']}\n")).text)
        assert {f["path"] for f in out["files"]} == set(task["file_scope"])


def test_unknown_stage_or_task_is_an_error_not_a_guess():
    prov = OfflineProvider()
    with pytest.raises(ProviderError):
        prov.complete(req("tester"))
    with pytest.raises(ProviderError):
        prov.complete(req("coder", "TASK_ID: T99\n"))


def test_missing_bundle_is_reported(tmp_path: Path):
    with pytest.raises(ProviderError):
        OfflineProvider(tmp_path)


def test_make_provider_needs_no_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert make_provider(Config(provider="offline")).name == "offline"


def test_selection_precedence_yaml_then_env(tmp_path: Path):
    yml = tmp_path / "c.yaml"
    yml.write_text("provider: gemini\n")
    assert load_config(yml, env={}).provider == "gemini"
    assert load_config(yml, env={"AGENTFLOW_PROVIDER": "offline"}).provider == "offline"
    with pytest.raises(ValueError):
        load_config(yml, env={"AGENTFLOW_PROVIDER": "nope"})


def test_flag_beats_env_and_yaml(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AGENTFLOW_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scenario = tmp_path / "r.md"
    scenario.write_text("A shortener.")
    runs = tmp_path / "runs"
    args = ["--runs-dir", str(runs), "--until", "executing"]
    res = CliRunner().invoke(main, ["run", str(scenario), "--no-prompt", "--run-id", "a", *args])
    assert res.exit_code != 0 and "GEMINI_API_KEY" in res.output  # env chose gemini, no key
    res = CliRunner().invoke(
        main,
        ["run", str(scenario), "--no-prompt", "--run-id", "b", "--provider", "offline", *args],
    )
    assert res.exit_code == 0, res.output
    rep = CliRunner().invoke(main, ["report", "b", "--runs-dir", str(runs)])
    assert "providers: offline" in rep.output and "canned reference" in rep.output
