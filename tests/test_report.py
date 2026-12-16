import pytest

from agentflow.report import build_report, format_report, percentile


def test_nearest_rank_percentiles():
    data = [10.0, 20.0, 30.0, 40.0]
    assert percentile(data, 50) == 20.0
    assert percentile(data, 90) == 40.0
    assert percentile(data, 100) == 40.0
    assert percentile([5.0], 50) == 5.0
    assert percentile([], 50) is None


def test_p100_is_always_the_maximum_and_input_order_does_not_matter():
    values = [3.0, 99.0, 1.0, 50.0, 7.0]
    assert percentile(values, 100) == 99.0
    assert percentile(values, 50) == percentile(sorted(values), 50)


def test_percentile_of_ten_values():
    data = [float(i) for i in range(1, 11)]
    assert percentile(data, 50) == 5.0
    assert percentile(data, 90) == 9.0


EVENTS = [
    {"event": "stage_finished", "stage": "planning", "duration_ms": 10.0},
    {"event": "stage_finished", "stage": "planning", "duration_ms": 30.0},
    {"event": "stage_finished", "stage": "executing", "duration_ms": 100.0},
    {"event": "llm_call", "tokens_in": 100, "tokens_out": 20, "cost_usd": 0.5, "cached": False},
    {"event": "llm_call", "tokens_in": 50, "tokens_out": 10, "cost_usd": 0.0, "cached": True},
    {"event": "gate_triggered", "reason": "ambiguity"},
    {"event": "gate_triggered", "reason": "ambiguity"},
    {"event": "gate_triggered", "reason": "deploy"},
    {"event": "approval_decision", "decision": "approve", "automatic": False},
    {"event": "approval_decision", "decision": "approve", "automatic": True},
    {"event": "approval_decision", "decision": "reject", "automatic": False},
    {"event": "agent_repair", "stage": "planning"},
    {"event": "run_completed"},
]


def test_report_totals_match_the_events():
    rep = build_report(EVENTS)
    assert rep["status"] == "completed"
    assert rep["stages"]["planning"] == {"runs": 2, "p50": 10.0, "p90": 30.0, "p100": 30.0}
    assert rep["all_stages"]["p100"] == 100.0 and rep["all_stages"]["runs"] == 3
    assert rep["llm"] == {
        "calls": 2,
        "cached": 1,
        "tokens_in": 150,
        "tokens_out": 30,
        "cost_usd": 0.5,
    }
    assert rep["live_calls"] == 1
    assert rep["gates"] == {"ambiguity": 2, "deploy": 1}
    assert rep["decisions"] == {"approve": 2, "reject": 1}
    assert rep["automatic_decisions"] == 1
    assert rep["repairs"] == 1


def test_empty_log_gives_an_empty_report():
    rep = build_report([])
    assert rep["status"] == "unknown" and rep["llm"]["calls"] == 0
    assert rep["all_stages"]["p50"] is None


def test_last_status_event_wins():
    rep = build_report([{"event": "run_paused"}, {"event": "run_completed"}])
    assert rep["status"] == "completed"


def test_a_resumed_run_is_reported_as_running_not_paused():
    # Found by running the CLI end to end: paused, then approved and resumed.
    for later in ("run_resumed", "run_stopped"):
        rep = build_report([{"event": "run_created"}, {"event": "run_paused"}, {"event": later}])
        assert rep["status"] == "running"


def test_format_report_is_readable():
    text = format_report(build_report(EVENTS))
    assert "planning" in text and "p100" in text
    assert "total 2 (live 1, replayed 1)" in text
    assert "cost $0.5000" in text
    assert "ambiguity" in text


@pytest.mark.parametrize("p", [50, 90, 100])
def test_percentiles_are_monotonic(p):
    data = [4.0, 8.0, 15.0, 16.0, 23.0, 42.0]
    assert percentile(data, 50) <= percentile(data, 90) <= percentile(data, 100)
    assert percentile(data, p) in data
