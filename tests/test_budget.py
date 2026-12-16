import pytest

from agentflow.config import Price, StageCfg
from agentflow.llm.budget import BudgetExceeded, BudgetGuard, DailyRequestCounter


def make_guard(tmp_path=None, **kw):
    counter = DailyRequestCounter(tmp_path) if tmp_path else None
    args = dict(
        stages={"coder": StageCfg(model="m", max_in=1000, max_out=500)},
        pricing={"m": Price(input_per_mtok=2.0, output_per_mtok=10.0)},
        run_cap_usd=1.0,
        soft_pct=80,
        counter=counter,
    )
    args.update(kw)
    return BudgetGuard(**args)


def test_ok_then_soft_then_hard_on_input_tokens():
    g = make_guard()
    assert g.status("coder") == "ok"
    g.record("coder", "m", 790, 0)
    assert g.status("coder") == "ok"
    g.record("coder", "m", 10, 0)  # 800 of 1000 = 80%
    assert g.status("coder") == "soft"
    g.record("coder", "m", 200, 0)  # 1000 of 1000
    assert g.status("coder") == "hard"
    with pytest.raises(BudgetExceeded, match="tokens in 1000/1000"):
        g.check("coder", "m")


def test_output_tokens_are_capped_too():
    g = make_guard()
    g.record("coder", "m", 1, 500)
    assert g.status("coder") == "hard"


def test_cost_is_computed_from_pricing():
    g = make_guard()
    cost = g.record("coder", "m", 100_000, 10_000)  # $0.20 + $0.10
    assert cost == pytest.approx(0.30)
    assert g.run_cost == pytest.approx(0.30)


def test_run_cap_applies_across_stages():
    g = make_guard(
        stages={
            "a": StageCfg(model="m", max_in=10**9, max_out=10**9),
            "b": StageCfg(model="m", max_in=10**9, max_out=10**9),
        },
        run_cap_usd=0.10,
    )
    g.record("a", "m", 50_000, 0)  # $0.10 spent in stage a
    assert g.status("b") == "hard"
    with pytest.raises(BudgetExceeded, match="run \\$"):
        g.check("b", "m")


def test_unknown_model_is_refused_not_free():
    g = make_guard()
    with pytest.raises(BudgetExceeded, match="no known price"):
        g.check("coder", "mystery-model")
    with pytest.raises(BudgetExceeded, match="no known price"):
        g.record("coder", "mystery-model", 1, 1)


def test_unconfigured_stage_is_refused():
    g = make_guard()
    with pytest.raises(BudgetExceeded, match="no budget configured"):
        g.check("surprise", "m")


def test_daily_request_cap(tmp_path):
    g = make_guard(tmp_path, daily_request_cap=3)
    for _ in range(2):
        g.record("coder", "m", 1, 1)
    assert g.status("coder") == "ok"  # 2 of 3 requests is 66%, below the 80% soft line
    g.record("coder", "m", 1, 1)  # third request reaches 100% of the cap
    assert g.status("coder") == "hard"
    with pytest.raises(BudgetExceeded, match="requests today 3/3"):
        g.check("coder", "m")


def test_daily_counter_persists_across_guards(tmp_path):
    make_guard(tmp_path).record("coder", "m", 1, 1)
    assert DailyRequestCounter(tmp_path).count() == 1


def test_snapshot_reports_status():
    g = make_guard()
    g.record("coder", "m", 900, 0)
    snap = g.snapshot()
    assert snap["stages"]["coder"]["status"] == "soft"
