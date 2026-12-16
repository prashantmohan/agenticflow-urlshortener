import http.client
import json
import threading

import pytest

from app.server import make_server


@pytest.fixture()
def server(tmp_path):
    srv = make_server(
        "127.0.0.1",
        0,
        str(tmp_path / "s.db"),
        shards=2,
        analytics_path=str(tmp_path / "a.db"),
        async_clicks=True,
        read_replicas=1,
    )
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()
    srv.store.close()


def call(srv, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    conn.request(method, path, json.dumps(body) if body is not None else None, headers or {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def test_custom_name_and_title_end_to_end(server):
    resp, data = call(
        server, "POST", "/api/links",
        {"url": "https://example.com/sale", "alias": "spring-sale", "title": "Spring sale"},
    )
    link = json.loads(data)
    assert resp.status == 201 and link["code"] == "spring-sale" and link["title"] == "Spring sale"
    assert link["short_url"].endswith("/spring-sale")
    resp, _ = call(server, "GET", "/spring-sale")
    assert resp.status == 302 and resp.getheader("Location") == "https://example.com/sale"


def test_taken_name_is_409_and_invalid_names_are_400(server):
    body = {"url": "https://example.com", "alias": "mine-1"}
    assert call(server, "POST", "/api/links", body)[0].status == 201
    assert call(server, "POST", "/api/links", body)[0].status == 409
    assert call(server, "POST", "/api/links", {**body, "alias": "ab"})[0].status == 400
    assert call(server, "POST", "/api/links", {**body, "alias": "api"})[0].status == 400
    long_title = {"url": "https://e.com", "title": "x" * 200}
    assert call(server, "POST", "/api/links", long_title)[0].status == 400
    assert call(server, "POST", "/api/links", {"url": "https://e.com", "title": 5})[0].status == 400


def test_availability_check(server):
    call(server, "POST", "/api/links", {"url": "https://example.com", "alias": "taken-x"})
    check = lambda a: json.loads(call(server, "GET", f"/api/aliases/{a}")[1])  # noqa: E731
    assert check("taken-x")["reason"] == "taken"
    assert check("free-name") == {"alias": "free-name", "available": True, "reason": "free"}
    assert check("api")["reason"] == "reserved"
    assert check("a%20b")["reason"] == "invalid"


def test_list_recent_links_with_titles(server):
    for i in range(3):
        call(server, "POST", "/api/links", {"url": f"https://e.com/{i}", "title": f"t{i}"})
    links = json.loads(call(server, "GET", "/api/links?limit=2")[1])["links"]
    assert [link["title"] for link in links] == ["t2", "t1"]


def test_stats_include_async_clicks(server):
    code = json.loads(call(server, "POST", "/api/links", {"url": "https://e.com"})[1])["code"]
    for _ in range(5):
        call(server, "GET", "/" + code, headers={"Referer": "https://news.example/x"})
    stats = json.loads(call(server, "GET", f"/api/links/{code}/stats")[1])
    assert stats["total_clicks"] == 5 and stats["referrers"] == {"news.example": 5}


def test_redirect_survives_a_dead_analytics_store(server):
    code = json.loads(call(server, "POST", "/api/links", {"url": "https://e.com"})[1])["code"]
    server.store._adb.execute("DROP TABLE clicks")
    for _ in range(3):
        assert call(server, "GET", "/" + code)[0].status == 302


def test_operator_report_json_and_page(server):
    code = json.loads(call(server, "POST", "/api/links", {"url": "https://e.com"})[1])["code"]
    for _ in range(4):
        call(server, "GET", "/" + code)
    call(server, "GET", "/nope")
    rep = json.loads(call(server, "GET", "/api/operator/report?minutes=5")[1])
    assert rep["total_requests"] >= 5
    assert set(rep["latency_ms"]) == {"p50", "p90", "p99", "p100"}
    assert rep["storage"]["shards"] == 2 and rep["storage"]["separate_analytics_store"]
    assert rep["cache"]["hits"] >= 1
    resp, page = call(server, "GET", "/operator")
    assert resp.status == 200 and b"Operator report" in page and b"p99" in page


def test_home_page_has_name_and_title_fields(server):
    _, page = call(server, "GET", "/")
    assert b'id="a"' in page and b'id="t"' in page and b"/api/aliases/" in page
