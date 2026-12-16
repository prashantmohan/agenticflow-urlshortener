"""Stage handlers for the specification phase: Requirements agent, spec gate, Planner agent
(OR-14). Later stages (Coder, Tester, Release) plug in the same way.
"""

from __future__ import annotations

import json
from pathlib import Path

from .. import clarify
from ..gates import GateTrigger, evaluate_spec
from ..llm import LLMClient
from ..machine import Handler, RunContext, StageResult
from ..schemas import Spec, TaskPlan, plan_coverage_errors
from .base import AgentOutputError, run_json_agent

PROMPTS = Path(__file__).parent / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def _schema_text(model: type) -> str:
    return json.dumps(model.model_json_schema(), separators=(",", ":"))  # type: ignore[attr-defined]


def _feedback_block(ctx: RunContext) -> str:
    return f"\n\n## Human feedback to apply\n{ctx.feedback}" if ctx.feedback else ""


def _baseline_block(ctx: RunContext) -> str:
    path = ctx.store.dir / "baseline_summary.txt"
    if not path.exists():
        return ""
    return (
        "\n\n## Existing product (baseline; keep its tests passing, change only what is needed)\n"
        + path.read_text(encoding="utf-8")
    )


def _retries_gate(stage: str, exc: AgentOutputError) -> StageResult:
    summary = f"{stage} agent could not produce valid output: {'; '.join(exc.errors[:3])}"
    return StageResult(stage, gate=GateTrigger("retries_exhausted", summary))


def _record_answers(ctx: RunContext, round_no: int, decisions: list) -> None:
    path = ctx.store.dir / "answers.json"
    rounds = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    rounds.append({"round": round_no, "decisions": [d.model_dump() for d in decisions]})
    path.write_text(json.dumps(rounds, indent=2), encoding="utf-8")
    ctx.audit.log(
        "clarification_answered",
        round=round_no,
        human=sum(d.source == "human" for d in decisions),
        defaulted=sum(d.source == "default" for d in decisions),
        decisions=[f"{d.id}:{d.source}" for d in decisions],
    )


def make_requirements_handler(client: LLMClient) -> Handler:
    def handler(ctx: RunContext) -> StageResult:
        cfg = ctx.config.stages["requirements"]
        clar: dict = dict(ctx.state.data.get("clarify") or {})
        decisions: list = []
        earlier: list = []
        spec_path = ctx.store.dir / "spec.json"
        if clar.get("pending") and spec_path.exists():
            previous = ctx.store.read_model("spec.json", Spec)
            earlier = previous.decisions
            decisions = clarify.resolve(ctx.feedback or "", previous)
            _record_answers(ctx, clar.get("round", 0) + 1, decisions)
        prompt = (
            "## Requirement\n"
            + ctx.store.requirement_text()
            + f"\n\n## Scenario\n{ctx.state.scenario}"
            + _baseline_block(ctx)
            + f"\n\n## JSON schema\n{_schema_text(Spec)}"
            + (clarify.prompt_block(decisions) if decisions else "")
            + _feedback_block(ctx)
        )
        try:
            spec = run_json_agent(
                client,
                ctx.audit,
                stage="requirements",
                model=cfg.model,
                system=load_prompt("requirements"),
                prompt=prompt,
                schema=Spec,
                max_repairs=ctx.config.max_repairs,
                max_output_tokens=min(cfg.max_out, 8192),
            )
        except AgentOutputError as exc:
            return _retries_gate("specifying", exc)

        # Deterministic fields are set by the harness, never trusted from the model.
        previous = ctx.state.data.get("spec_version", 0)
        spec.version = int(previous) + 1
        spec.scenario = ctx.state.scenario
        if decisions:
            spec = clarify.apply(spec, decisions, earlier)
            clar = {"pending": False, "round": clar.get("round", 0) + 1}
            ctx.state.data["clarify"] = clar
        ctx.state.data["spec_version"] = spec.version
        ctx.store.write_model("spec.json", spec)
        return StageResult("spec_gate")

    return handler


def spec_gate_handler(ctx: RunContext) -> StageResult:
    spec = ctx.store.read_model("spec.json", Spec)
    gate = evaluate_spec(spec, ctx.config, [str(ctx.store.dir / "spec.json")])
    if gate is not None and gate.reason == "ambiguity":
        clar = dict(ctx.state.data.get("clarify") or {})
        if clar.get("round", 0) >= clarify.MAX_ROUNDS:
            gate = GateTrigger(
                "retries_exhausted",
                f"still ambiguous after {clarify.MAX_ROUNDS} answer rounds: "
                + gate.summary.splitlines()[0],
                gate.artifact_paths,
            )
        else:
            clar["pending"] = True
            ctx.state.data["clarify"] = clar
        # Answers go back to the Requirements agent; nothing is planned or built meanwhile.
        return StageResult("specifying", gate=gate)
    return StageResult("planning", gate=gate)


def make_planner_handler(client: LLMClient) -> Handler:
    def handler(ctx: RunContext) -> StageResult:
        cfg = ctx.config.stages["planner"]
        spec = ctx.store.read_model("spec.json", Spec)
        prompt = (
            "## Approved specification\n"
            + spec.model_dump_json()
            + f"\n\n## Scenario\n{ctx.state.scenario}"
            + _baseline_block(ctx)
            + f"\n\n## JSON schema\n{_schema_text(TaskPlan)}"
            + _feedback_block(ctx)
        )
        try:
            plan = run_json_agent(
                client,
                ctx.audit,
                stage="planner",
                model=cfg.model,
                system=load_prompt("planner"),
                prompt=prompt,
                schema=TaskPlan,
                validate=lambda p: plan_coverage_errors(spec, p),
                max_repairs=ctx.config.max_repairs,
                max_output_tokens=min(cfg.max_out, 8192),
            )
        except AgentOutputError as exc:
            return _retries_gate("planning", exc)
        ctx.store.write_model("tasks.json", plan)
        return StageResult("executing")

    return handler


def build_handlers(client: LLMClient) -> dict[str, Handler]:
    """Handlers available in this build. Stages without one fail the run with a clear reason."""
    from .coder import make_coder_handler
    from .release import (
        deploy_gate_handler,
        deploying_handler,
        make_release_handler,
        make_reporting_handler,
    )
    from .tester import make_tester_handler

    provider = getattr(client.provider, "name", "replay")
    return {
        "specifying": make_requirements_handler(client),
        "spec_gate": spec_gate_handler,
        "planning": make_planner_handler(client),
        "executing": make_coder_handler(client),
        "verifying": make_tester_handler(),
        "releasing": make_release_handler(provider),
        "deploy_gate": deploy_gate_handler,
        "deploying": deploying_handler,
        "reporting": make_reporting_handler(provider),
    }
