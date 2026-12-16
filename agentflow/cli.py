"""Command line interface (OR-11): run, approvals, approve, resume, report, trace."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import click

from . import brownfield
from . import rollback as rollback_mod
from .agents import build_handlers
from .approvals import (
    AlreadyDecided,
    ApprovalService,
    InvalidDecision,
    UnknownApproval,
    find_request,
)
from .config import PROVIDERS, Config, load_config
from .llm import BudgetGuard, DailyRequestCounter, LLMClient, ProviderError
from .llm.providers import make_provider
from .machine import NotDecided, Orchestrator, RunPaused
from .report import aggregate_reports, build_report, format_aggregate, format_report
from .runstore import RunExists, RunNotFound, RunStore, list_runs
from .schemas import RunState
from .trace import check_all


def _common_options(fn: Callable[..., Any]) -> Callable[..., Any]:
    opts = [
        click.option("--runs-dir", default="runs", show_default=True, type=click.Path()),
        click.option("--config", "config_path", default="agentflow.yaml", show_default=True),
        click.option("--provider", type=click.Choice(list(PROVIDERS))),
        click.option("--fixture", "fixture_path", type=click.Path(exists=True, dir_okay=False)),
        click.option("--mode", type=click.Choice(["live", "record", "replay"])),
        click.option("--cache-dir", type=click.Path(), help="Recording to read or write."),
        click.option("--until", help="Stop before this stage runs."),
    ]
    for opt in reversed(opts):
        fn = opt(fn)
    return fn


def _runtime(
    store: RunStore,
    *,
    config_path: str,
    provider: str | None,
    fixture_path: str | None,
    mode: str | None,
    cache_dir: str | None,
    until: str | None,
) -> Orchestrator:
    try:
        cfg: Config = load_config(config_path)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if provider:
        cfg.provider = provider  # type: ignore[assignment]
    if mode:
        cfg.mode = mode  # type: ignore[assignment]
    fixture = json.loads(Path(fixture_path).read_text()) if fixture_path else None
    try:
        prov = None if cfg.mode == "replay" else make_provider(cfg, fixture=fixture)
    except ProviderError as exc:
        raise click.ClickException(str(exc)) from exc
    guard = BudgetGuard.from_config(cfg, DailyRequestCounter(store.runs_dir / ".usage"))
    client = LLMClient(
        provider=prov,
        mode=cfg.mode,
        guard=guard,
        cache_dir=Path(cache_dir) if cache_dir else store.dir / "llm_cache",
        audit=store.audit(),
    )
    return Orchestrator(store, build_handlers(client), cfg, until=until)


def _load_store(runs_dir: str, run_id: str) -> RunStore:
    store = RunStore(runs_dir, run_id)
    try:
        store.load()
    except RunNotFound as exc:
        raise click.ClickException(str(exc)) from exc
    return store


def _show(state: RunState) -> None:
    click.echo(f"run {state.run_id}: {state.status} (stage: {state.stage})")
    if state.failure_reason:
        click.echo(f"  reason: {state.failure_reason}")


def _interactive(orch: Orchestrator, state: RunState) -> RunState:
    while state.status == "paused" and state.pending_approval_id:
        req = orch.approvals.get(state.pending_approval_id)
        click.echo(f"\napproval needed [{req.reason}] at {req.stage}\n  {req.summary}")
        for path in req.artifact_paths:
            click.echo(f"  see: {path}")
        choice = click.prompt("decision", type=click.Choice(list(req.options)), default="approve")
        comment = click.prompt("comment", default="", show_default=False)
        orch.approvals.decide(req.id, choice, comment=comment, decided_by="terminal")  # type: ignore[arg-type]
        state = orch.resume()
        _show(state)
    return state


@click.group()
def main() -> None:
    """agentflow: a spec-driven, gated, auditable agentic SDLC harness."""


@main.command()
@click.argument("requirement_file", type=click.Path(exists=True, dir_okay=False))
@click.option(
    "--scenario",
    type=click.Choice(["greenfield", "brownfield", "ambiguous"]),
    default="greenfield",
    show_default=True,
)
@click.option(
    "--baseline",
    type=click.Path(exists=True, file_okay=False),
    help="Brownfield: product folder to change (offline: the bundled one).",
)
@click.option("--run-id", help="Defaults to a timestamp.")
@click.option("--prompt/--no-prompt", "prompt", default=None, help="Ask at gates (default: tty).")
@_common_options
def run(
    requirement_file: str,
    scenario: str,
    run_id: str | None,
    baseline: str | None,
    prompt: bool | None,
    runs_dir: str,
    **opts: Any,
) -> None:
    """Start a run from a requirement file."""
    run_id = run_id or datetime.now().strftime("run-%Y%m%d-%H%M%S")
    store = RunStore(runs_dir, run_id)
    try:
        store.create(scenario, Path(requirement_file).read_text(encoding="utf-8"))  # type: ignore[arg-type]
    except RunExists as exc:
        raise click.ClickException(str(exc)) from exc
    orch = _runtime(store, **opts)
    if scenario in ("brownfield", "ambiguous") and (baseline or scenario == "brownfield"):
        base = Path(baseline) if baseline else None
        if base is None and orch.config.provider == "offline":
            from .offline import DEFAULT_BUNDLE

            base = DEFAULT_BUNDLE / "product"
        if base is None:
            raise click.ClickException("brownfield needs --baseline <product folder>")
        try:
            brownfield.seed(store.dir, base)
        except (FileNotFoundError, ValueError) as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"baseline: {base}")
    elif scenario == "ambiguous" and orch.config.provider == "offline":
        import tempfile

        from .offline import merged_baseline

        with tempfile.TemporaryDirectory() as tmp:
            base = merged_baseline(Path(tmp) / "product")
            brownfield.seed(store.dir, base)
        click.echo("baseline: the bundled shortener v2 (greenfield + brownfield)")
    state = orch.run()
    _show(state)
    if state.status == "paused":
        if sys.stdin.isatty() if prompt is None else prompt:
            state = _interactive(orch, state)
        else:
            click.echo(f"  decide with: agentflow approve {state.pending_approval_id}")
            click.echo(f"  then:        agentflow resume {run_id}")
    if state.status == "failed":
        sys.exit(1)


@main.command()
@click.option("--runs-dir", default="runs", show_default=True, type=click.Path())
def approvals(runs_dir: str) -> None:
    """List approval requests that still need a decision."""
    found = 0
    for rid in list_runs(runs_dir):
        for req in ApprovalService(Path(runs_dir) / rid).pending():
            found += 1
            click.echo(f"{req.id}  [{req.reason}]  {req.stage}: {req.summary}")
    if not found:
        click.echo("nothing pending")


@main.command()
@click.argument("approval_id")
@click.option("--decision", type=click.Choice(["approve", "reject", "edit", "abort"]))
@click.option("--comment", default="")
@click.option("--by", "decided_by", default="cli", show_default=True)
@click.option("--runs-dir", default="runs", show_default=True, type=click.Path())
def approve(
    approval_id: str, decision: str | None, comment: str, decided_by: str, runs_dir: str
) -> None:
    """Decide an approval request (approve, reject, edit or abort)."""
    try:
        svc = find_request(runs_dir, approval_id)
        req = svc.get(approval_id)
        click.echo(f"[{req.reason}] {req.stage}: {req.summary}")
        for path in req.artifact_paths:
            click.echo(f"  see: {path}")
        if decision is None:
            decision = click.prompt("decision", type=click.Choice(list(req.options)))
            comment = comment or click.prompt("comment", default="", show_default=False)
        svc.decide(approval_id, decision, comment=comment, decided_by=decided_by)  # type: ignore[arg-type]
    except (UnknownApproval, AlreadyDecided, InvalidDecision) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{approval_id}: {decision}. Now run: agentflow resume {svc.run_id}")


@main.command()
@click.argument("run_id")
@_common_options
def resume(run_id: str, runs_dir: str, **opts: Any) -> None:
    """Continue a paused run after its approval has been decided."""
    store = _load_store(runs_dir, run_id)
    orch = _runtime(store, **opts)
    try:
        state = orch.run() if store.load().status == "running" else orch.resume()
    except (NotDecided, RunPaused, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    _show(state)
    if state.status == "paused":
        click.echo(f"  decide with: agentflow approve {state.pending_approval_id}")
    if state.status == "failed":
        sys.exit(1)


@main.command()
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8700, show_default=True, type=int)
@_common_options
def web(host: str, port: int, runs_dir: str, **opts: Any) -> None:
    """Serve the local operator page: runs, pending approvals, approve/reject/edit/abort."""
    from .web import OperatorApp, serve

    def resume_run(run_id: str) -> None:
        store = _load_store(runs_dir, run_id)
        _runtime(store, **opts).resume()

    app = OperatorApp(runs_dir, resume_run)
    server = serve(app, host, port)
    click.echo(f"operator page: http://{host}:{port}/  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        click.echo("stopped")


@main.command()
@click.argument("run_id", required=False)
@click.option("--runs-dir", default="runs", show_default=True, type=click.Path())
@click.option("--json", "as_json", is_flag=True)
@click.option("--all", "everything", is_flag=True, help="Aggregate every run in the folder.")
def report(run_id: str | None, runs_dir: str, as_json: bool, everything: bool) -> None:
    """Show stage durations (p50, p90, p100), cost, gates, decisions and reliability for a run,
    or with --all the success rate, retries, rollbacks and MTTR across all runs."""
    if everything:
        runs = [_load_store(runs_dir, rid).audit().read() for rid in list_runs(runs_dir)]
        agg = aggregate_reports(runs)
        click.echo(json.dumps(agg, indent=2) if as_json else format_aggregate(agg))
        return
    if not run_id:
        raise click.ClickException("give a run id, or use --all")
    store = _load_store(runs_dir, run_id)
    rep = build_report(store.audit().read())
    click.echo(json.dumps(rep, indent=2) if as_json else format_report(rep))


@main.command()
@click.argument("run_id")
@click.option("--to", "to_task", help="Keep this task and undo every task applied after it.")
@click.option("--all", "undo_all", is_flag=True, help="Undo every applied task.")
@click.option("--runs-dir", default="runs", show_default=True, type=click.Path())
def rollback(run_id: str, to_task: str | None, undo_all: bool, runs_dir: str) -> None:
    """Undo applied tasks (newest first) and leave the run ready to `resume`."""
    if bool(to_task) == undo_all:
        raise click.ClickException("choose exactly one of --to <task> or --all")
    store = _load_store(runs_dir, run_id)
    state = store.load()
    if state.status == "running":
        raise click.ClickException("the run is executing; stop it before rolling back")
    try:
        result = rollback_mod.rollback_to(store.dir, None if undo_all else to_task)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    store.audit().log("rollback", reason="operator", undone=result["undone"], evidence=None)
    if state.status in ("failed", "aborted", "completed"):
        state.status, state.stage, state.failure_reason = "running", "executing", None
        state.pending_approval_id = state.paused_from = state.resume_next = None
        store.save(state)
    elif state.status == "paused":
        state.stage = "executing"
        store.save(state)
    click.echo(f"undone: {', '.join(result['undone']) or 'nothing'}")
    click.echo(f"  continue with: agentflow resume {run_id}")


@main.command()
@click.option("--specs-dir", default="specs", show_default=True, type=click.Path(exists=True))
@click.option("--root", default=".", show_default=True, type=click.Path(exists=True))
def trace(specs_dir: str, root: str) -> None:
    """Check that every requirement has a task and every done task has its tests."""
    results = check_all(Path(specs_dir), Path(root))
    bad = False
    for name, errors in results.items():
        if errors:
            bad = True
            click.echo(f"{name}: {len(errors)} problem(s)")
            for e in errors:
                click.echo(f"  - {e}")
        else:
            click.echo(f"{name}: ok")
    if not results:
        click.echo("no spec directories found")
        bad = True
    if bad:
        sys.exit(1)
