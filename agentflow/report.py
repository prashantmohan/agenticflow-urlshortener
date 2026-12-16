"""Run report built from the audit log (OR-12)."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile. p=100 is the maximum."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def _pcts(values: list[float]) -> dict[str, float | None]:
    return {f"p{p}": percentile(values, p) for p in (50, 90, 100)}


def _when(event: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(str(event.get("ts")))
    except ValueError:
        return None


def reliability(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Retries, rollbacks, parallel groups and MTTR, all from the audit log (OR-321).

    A failure is a Coder attempt that produced nothing usable or a failed Tester verdict. It is
    recovered by the next applied change for the same task, or the next passing verdict.
    """
    retries = rollbacks = 0
    groups = {"groups": 0, "wall_ms": 0.0, "branch_ms": 0.0}
    open_task: dict[str, datetime] = {}
    open_tests: datetime | None = None
    recovered: list[float] = []
    for e in events:
        kind, at = e.get("event"), _when(e)
        if kind == "rollback":
            rollbacks += 1
        elif kind == "parallel_group_joined":
            groups["groups"] += 1
            groups["wall_ms"] += float(e.get("wall_ms", 0))
            groups["branch_ms"] += float(e.get("branch_ms", 0))
        elif kind == "task_attempt_failed" and at:
            retries += 1
            open_task.setdefault(str(e.get("task_id")), at)
        elif kind == "task_applied" and at and str(e.get("task_id")) in open_task:
            recovered.append((at - open_task.pop(str(e["task_id"]))).total_seconds())
        elif kind == "tester_verdict" and at:
            if e.get("verdict") == "fail":
                retries += 1
                open_tests = open_tests or at
            elif open_tests is not None:
                recovered.append((at - open_tests).total_seconds())
                open_tests = None
    unrecovered = len(open_task) + (1 if open_tests is not None else 0)
    stamps = [t for t in (_when(e) for e in events) if t]
    return {
        "retries": retries,
        "rollbacks": rollbacks,
        "parallel": {
            **groups,
            "saved_ms": round(groups["branch_ms"] - groups["wall_ms"], 1),
        },
        "failures_recovered": len(recovered),
        "failures_unrecovered": unrecovered,
        "mttr_s": round(sum(recovered) / len(recovered), 3) if recovered else None,
        "recovery_s": recovered,
        "wall_s": round((max(stamps) - min(stamps)).total_seconds(), 3) if stamps else 0.0,
    }


def build_report(events: list[dict[str, Any]]) -> dict[str, Any]:
    durations: dict[str, list[float]] = defaultdict(list)
    llm = {"calls": 0, "cached": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
    gates: Counter[str] = Counter()
    decisions: Counter[str] = Counter()
    automatic = repairs = 0
    providers: set[str] = set()
    status = "unknown"

    for e in events:
        kind = e.get("event")
        if kind == "stage_finished":
            durations[e["stage"]].append(float(e["duration_ms"]))
        elif kind == "llm_call":
            llm["calls"] += 1
            llm["cached"] += int(bool(e.get("cached")))
            llm["tokens_in"] += int(e.get("tokens_in", 0))
            llm["tokens_out"] += int(e.get("tokens_out", 0))
            llm["cost_usd"] += float(e.get("cost_usd", 0.0))
            if e.get("provider"):
                providers.add(str(e["provider"]))
        elif kind == "gate_triggered":
            gates[e["reason"]] += 1
        elif kind == "approval_decision":
            decisions[e["decision"]] += 1
            automatic += int(bool(e.get("automatic")))
        elif kind == "agent_repair":
            repairs += 1
        elif kind in ("run_completed", "run_failed", "run_aborted", "run_paused"):
            status = kind.removeprefix("run_")
        elif kind in ("run_created", "run_resumed", "run_stopped"):
            status = "running"

    every = [d for ds in durations.values() for d in ds]
    llm["cost_usd"] = round(float(llm["cost_usd"]), 6)
    return {
        "status": status,
        "stages": {s: {"runs": len(ds), **_pcts(ds)} for s, ds in durations.items()},
        "all_stages": {"runs": len(every), **_pcts(every)},
        "llm": llm,
        "providers": sorted(providers),
        "live_calls": llm["calls"] - llm["cached"],
        "gates": dict(gates),
        "decisions": dict(decisions),
        "automatic_decisions": automatic,
        "repairs": repairs,
        "reliability": reliability(events),
    }


def _fmt(v: float | None) -> str:
    return "-" if v is None else f"{v:.1f}"


def format_report(rep: dict[str, Any]) -> str:
    lines = [f"status: {rep['status']}", "", "stage durations (ms)"]
    lines.append(f"  {'stage':<14}{'runs':>5}{'p50':>10}{'p90':>10}{'p100':>10}")
    rows = [*rep["stages"].items(), ("ALL", rep["all_stages"])]
    for name, r in rows:
        cells = "".join(f"{_fmt(r[k]):>10}" for k in ("p50", "p90", "p100"))
        lines.append(f"  {name:<14}{r['runs']:>5}{cells}")
    llm = rep["llm"]
    lines += [
        "",
        "model calls",
        f"  total {llm['calls']} (live {rep['live_calls']}, replayed {llm['cached']})",
        f"  tokens in {llm['tokens_in']}, out {llm['tokens_out']}",
        f"  cost ${llm['cost_usd']:.4f}",
        f"  providers: {', '.join(rep.get('providers', [])) or 'none'}",
        "",
        f"gates by reason: {rep['gates'] or 'none'}",
        f"decisions: {rep['decisions'] or 'none'} (automatic: {rep['automatic_decisions']})",
        f"agent repairs: {rep['repairs']}",
    ]
    rel = rep.get("reliability")
    if rel:
        par = rel["parallel"]
        mttr = "-" if rel["mttr_s"] is None else f"{rel['mttr_s']:.2f}s"
        lines += [
            "",
            "reliability",
            f"  retries {rel['retries']}, rollbacks {rel['rollbacks']}",
            f"  failures recovered {rel['failures_recovered']}, "
            f"unrecovered {rel['failures_unrecovered']}, MTTR {mttr}",
            f"  parallel groups {par['groups']} (wall {par['wall_ms']:.0f} ms, "
            f"branches {par['branch_ms']:.0f} ms, saved {par['saved_ms']:.0f} ms)",
        ]
    if "offline" in rep.get("providers", []):
        lines += ["", "NOTE: offline provider. Output is a canned reference, not model-generated."]
    return "\n".join(lines)


def aggregate_reports(runs: list[list[dict[str, Any]]]) -> dict[str, Any]:
    """Success rate, retries, rollbacks, MTTR and latency across several runs (OR-322)."""
    reports = [build_report(events) for events in runs]
    by_status = Counter(r["status"] for r in reports)
    finished = by_status["completed"] + by_status["failed"] + by_status["aborted"]
    recovery = [x for r in reports for x in r["reliability"]["recovery_s"]]
    totals = [
        sum(float(e["duration_ms"]) for e in events if e.get("event") == "stage_finished")
        for events in runs
    ]
    n = len(reports)
    return {
        "runs": n,
        "by_status": dict(by_status),
        "success_rate": round(by_status["completed"] / finished, 3) if finished else None,
        "retries_per_run": round(sum(r["reliability"]["retries"] for r in reports) / n, 2)
        if n
        else 0,
        "rollbacks": sum(r["reliability"]["rollbacks"] for r in reports),
        "rollbacks_per_run": round(sum(r["reliability"]["rollbacks"] for r in reports) / n, 2)
        if n
        else 0,
        "mttr_s": round(sum(recovery) / len(recovery), 3) if recovery else None,
        "failures_recovered": len(recovery),
        "failures_unrecovered": sum(r["reliability"]["failures_unrecovered"] for r in reports),
        "active_ms": _pcts(totals),
        "cost_usd": round(sum(r["llm"]["cost_usd"] for r in reports), 6),
    }


def format_aggregate(agg: dict[str, Any]) -> str:
    rate = "-" if agg["success_rate"] is None else f"{agg['success_rate'] * 100:.0f}%"
    mttr = "-" if agg["mttr_s"] is None else f"{agg['mttr_s']:.2f}s"
    a = agg["active_ms"]
    return "\n".join(
        [
            f"runs: {agg['runs']}  {agg['by_status'] or ''}",
            f"success rate (completed / finished): {rate}",
            f"retries per run: {agg['retries_per_run']}   rollbacks: {agg['rollbacks']}"
            f" ({agg['rollbacks_per_run']} per run)",
            f"MTTR: {mttr}  (recovered {agg['failures_recovered']},"
            f" unrecovered {agg['failures_unrecovered']})",
            f"active time per run (ms): p50 {_fmt(a['p50'])}, p90 {_fmt(a['p90'])},"
            f" p100 {_fmt(a['p100'])}  (excludes time waiting for a human)",
            f"cost: ${agg['cost_usd']:.4f}",
        ]
    )
