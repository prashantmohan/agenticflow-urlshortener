import pytest

from app.store import CodeTaken, Store


def test_create_and_get():
    s = Store()
    link = s.create_link("https://example.com")
    assert len(link["code"]) == 7
    assert s.get_link(link["code"])["url"] == "https://example.com"
    assert s.get_link("missing") is None


def test_alias_conflict():
    s = Store()
    s.create_link("https://a.example", alias="taken")
    with pytest.raises(CodeTaken):
        s.create_link("https://b.example", alias="taken")


def test_stats_breakdowns():
    s = Store()
    code = s.create_link("https://example.com")["code"]
    s.record_click(code, "news.example", "mobile", "Safari", "v1")
    s.record_click(code, "direct", "desktop", "Chrome", "v1")
    s.record_click(code, "direct", "desktop", "Chrome", "v2")
    st = s.link_stats(code)
    assert st["total_clicks"] == 3
    assert st["unique_visitors"] == 2
    assert st["referrers"]["direct"] == 2
    assert st["devices"] == {"mobile": 1, "desktop": 2}
    assert sum(st["clicks_by_day"].values()) == 3
    assert s.link_stats("missing") is None


def test_platform_metrics_success_and_failure():
    s = Store()
    for ms in (1.0, 2.0, 3.0, 4.0):
        s.record_request("redirect", 302, ms)
    s.record_request("redirect", 500, 10.0)
    s.record_request("redirect", 404, 1.0)
    m = s.platform_metrics()
    assert m["window_requests"] == 6
    assert m["failure_rate"] == pytest.approx(1 / 6)
    assert m["client_error_rate"] == pytest.approx(1 / 6)
    assert m["latency_ms"]["p100"] == 10.0
