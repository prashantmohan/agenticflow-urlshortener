import http.client
import json
import threading

import pytest

from app.server import make_server


@pytest.fixture()
def server():
    srv = make_server("127.0.0.1", 0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    payload = json.dumps(body) if body is not None else None
    conn.request(method, path, body=payload, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def create(srv, **extra):
    resp, data = call(srv, "POST", "/api/links", {"url": "https://example.com/x", **extra})
    return resp.status, json.loads(data)


def test_health(server):
    resp, data = call(server, "GET", "/healthz")
    assert resp.status == 200 and json.loads(data) == {"status": "ok"}


def test_create_returns_seven_char_code(server):
    status, link = create(server)
    assert status == 201 and len(link["code"]) == 7
    assert link["short_url"].endswith("/" + link["code"])


@pytest.mark.parametrize("bad", ["ftp://x.example", "not a url", "", None, 5])
def test_rejects_invalid_urls(server, bad):
    resp, _ = call(server, "POST", "/api/links", {"url": bad})
    assert resp.status == 400


def test_alias_and_conflict(server):
    assert create(server, alias="launch")[0] == 201
    assert create(server, alias="launch")[0] == 409
    assert create(server, alias="x")[0] == 400


def test_redirect_is_302_and_unknown_is_404(server):
    _, link = create(server)
    resp, _ = call(server, "GET", "/" + link["code"])
    assert resp.status == 302
    assert resp.getheader("Location") == "https://example.com/x"
    assert call(server, "GET", "/nope123")[0].status == 404


def test_expired_link_is_410(server):
    _, link = create(server, expires_in=0.01)
    import time

    time.sleep(0.05)
    assert call(server, "GET", "/" + link["code"])[0].status == 410


def test_stats_count_clicks_and_breakdowns(server):
    _, link = create(server)
    hdr = {"Referer": "https://news.example/a", "User-Agent": "Mozilla/5.0 (iPhone) Mobile Safari"}
    call(server, "GET", "/" + link["code"], headers=hdr)
    call(server, "GET", "/" + link["code"])
    resp, data = call(server, "GET", f"/api/links/{link['code']}/stats")
    stats = json.loads(data)
    assert resp.status == 200 and stats["total_clicks"] == 2
    assert stats["referrers"]["news.example"] == 1
    assert stats["devices"]["mobile"] == 1
    assert call(server, "GET", "/api/links/nope/stats")[0].status == 404


def test_metrics_report_rates_and_percentiles(server):
    _, link = create(server)
    for _ in range(5):
        call(server, "GET", "/" + link["code"])
    call(server, "GET", "/missing")
    _, data = call(server, "GET", "/api/metrics")
    m = json.loads(data)
    assert m["links"] == 1 and m["clicks"] == 5
    assert m["failure_rate"] == 0
    assert m["client_error_rate"] > 0
    assert set(m["latency_ms"]) == {"p50", "p90", "p99", "p100"}
    assert m["latency_ms"]["p100"] >= m["latency_ms"]["p50"]


def test_no_raw_ip_is_stored(server):
    _, link = create(server)
    call(server, "GET", "/" + link["code"])
    rows = server.store._db.execute("SELECT * FROM clicks").fetchall()
    assert rows and all("127.0.0.1" not in str(r) for r in rows)
