from app.rollup import build_report


def test_buckets_by_minute_with_rates_and_percentiles():
    now = 1_000_000.0
    rows = [(now - 5, "redirect", 302, float(i)) for i in range(1, 11)]
    rows += [(now - 5, "redirect", 500, 50.0), (now - 70, "create", 201, 3.0)]
    rep = build_report(rows, minutes=5, now=now)
    assert rep["total_requests"] == 12 and len(rep["series"]) == 2
    newest = rep["series"][-1]
    assert newest["server_errors"] == 1 and newest["p100"] == 50.0
    assert abs(newest["failure_rate"] - 1 / 11) < 1e-9
    assert rep["by_route"]["redirect"] == 11


def test_rows_outside_the_window_are_ignored():
    rep = build_report([(0.0, "r", 200, 1.0)], minutes=1, now=1000.0)
    assert rep["total_requests"] == 0 and rep["series"] == []
