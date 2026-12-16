"""T304 / OR-321, OR-322: retries, rollbacks, parallel groups, MTTR and the cross-run aggregate."""

from __future__ import annotations

from typing import Any

from click.testing import CliRunner

from agentflow.cli import main
from agentflow.report import aggregate_reports, build_report, format_aggregate, format_report


def ev(kind: str, sec: float, **fields: Any) -> dict[str, Any]:
    ms = int(sec * 1000)
    return {
        "ts": f"2026-12-14T10:00:{ms // 1000:02d}.{ms % 1000:03d}+00:00",
        "event": kind,
        **fields,
    }


def test_mttr_is_failure_to_next_success_for_the_same_task():
    events = [
        ev("run_created", 0),
        ev("task_attempt_failed", 1, task_id="T1"),
        ev("task_attempt_failed", 3, task_id="T1"),  # same episode: still open
        ev("task_applied", 5, task_id="T1"),
    ]
    rel = build_report(events)["reliability"]
    assert rel["retries"] == 2 and rel["failures_recovered"] == 1
    assert rel["mttr_s"] == 4.0 and rel["failures_unrecovered"] == 0


def test_tester_failure_recovers_on_the_next_pass_and_unrecovered_is_counted():
    events = [
        ev("tester_verdict", 10, verdict="fail"),
        ev("tester_verdict", 16, verdict="pass"),
        ev("task_attempt_failed", 20, task_id="T2"),
    ]
    rel = build_report(events)["reliability"]
    assert rel["mttr_s"] == 6.0 and rel["failures_unrecovered"] == 1 and rel["retries"] == 2


def test_no_failures_means_no_mttr():
    rel = build_report([ev("run_created", 0), ev("run_completed", 2)])["reliability"]
    assert rel["mttr_s"] is None and rel["retries"] == 0 and rel["wall_s"] == 2.0


def test_rollbacks_and_parallel_savings_are_reported():
    events = [
        ev("parallel_group_joined", 1, tasks=["A", "B"], wall_ms=410.0, branch_ms=800.0),
        ev("parallel_group_joined", 2, tasks=["C", "D"], wall_ms=100.0, branch_ms=190.0),
        ev("rollback", 3, reason="failed", undone=["B", "A"]),
    ]
    rel = build_report(events)["reliability"]
    assert rel["rollbacks"] == 1 and rel["parallel"]["groups"] == 2
    assert rel["parallel"]["saved_ms"] == 480.0
    text = format_report(build_report(events))
    assert "rollbacks 1" in text and "parallel groups 2" in text


def run(status_event: str, *extra: dict[str, Any]) -> list[dict[str, Any]]:
    return [ev("run_created", 0), *extra, ev(status_event, 9)]


def test_aggregate_success_rate_ignores_runs_still_waiting_for_a_human():
    runs = [
        run("run_completed"),
        run("run_completed"),
        run("run_failed"),
        run("run_aborted"),
        run("run_paused"),
    ]
    agg = aggregate_reports(runs)
    assert agg["runs"] == 5 and agg["by_status"]["completed"] == 2
    assert agg["success_rate"] == 0.5  # 2 of the 4 that finished
    assert "50%" in format_aggregate(agg)


def test_aggregate_mttr_retries_and_rollbacks_across_runs():
    runs = [
        run(
            "run_completed",
            ev("task_attempt_failed", 1, task_id="T"),
            ev("task_applied", 3, task_id="T"),
        ),
        run("run_failed", ev("rollback", 5, reason="failed", undone=["T"])),
        run("run_completed"),
    ]
    agg = aggregate_reports(runs)
    assert agg["mttr_s"] == 2.0 and agg["rollbacks"] == 1
    assert agg["retries_per_run"] == round(1 / 3, 2)


def test_aggregate_of_no_runs_is_safe():
    agg = aggregate_reports([])
    assert agg["runs"] == 0 and agg["success_rate"] is None and agg["mttr_s"] is None
    assert "runs: 0" in format_aggregate(agg)


def test_active_latency_excludes_human_wait_time():
    events = [
        ev("run_created", 0),
        {**ev("stage_finished", 1), "stage": "planning", "duration_ms": 120.0},
        ev("run_paused", 2),
        {**ev("stage_finished", 500), "stage": "verifying", "duration_ms": 80.0},
    ]
    assert aggregate_reports([events])["active_ms"]["p100"] == 200.0


def test_report_all_command_reads_a_runs_folder(tmp_path):
    from agentflow.runstore import RunStore

    for rid, last in (("r1", "run_completed"), ("r2", "run_failed")):
        store = RunStore(tmp_path / "runs", rid)
        store.create("greenfield", "x")
        for e in run(last):
            store.audit().log(e["event"])
    res = CliRunner().invoke(main, ["report", "--all", "--runs-dir", str(tmp_path / "runs")])
    assert res.exit_code == 0 and "success rate" in res.output and "runs: 2" in res.output
    assert CliRunner().invoke(main, ["report", "--runs-dir", str(tmp_path / "runs")]).exit_code != 0
