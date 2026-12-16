"""Hostile input against the version 2 surface: names, titles, list and report parameters."""

import http.client
import json
import threading
from urllib.parse import quote

import pytest

from app.server import PAGE, make_server, operator_page


@pytest.fixture()
def server(tmp_path):
    srv = make_server(
        "127.0.0.1", 0, str(tmp_path / "s.db"),
        shards=3, analytics_path=str(tmp_path / "a.db"), async_clicks=True, read_replicas=1,
    )  # fmt: skip
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()
    srv.store.close()


def call(srv, method, path, body=None, raw=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    payload = raw if raw is not None else (json.dumps(body) if body is not None else None)
    conn.request(method, path, body=payload, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def links_count(srv):
    return srv.store.platform_metrics()["links"]


XSS = ['<script>alert(1)</script>', '"><img src=x onerror=alert(1)>', "'; DROP TABLE links;--",
       "{{7*7}}", "${7*7}", "<svg/onload=alert(1)>", "‮gnp.exe"]  # fmt: skip


@pytest.mark.parametrize("title", XSS)
def test_hostile_titles_are_stored_as_inert_text_and_returned_as_json(server, title):
    resp, data = call(server, "POST", "/api/links", {"url": "https://example.com", "title": title})
    assert resp.status == 201
    assert resp.getheader("Content-Type") == "application/json"
    assert resp.getheader("X-Content-Type-Options") == "nosniff"
    assert json.loads(data)["title"] == " ".join(title.split())
    listing = call(server, "GET", "/api/links")[0]
    assert listing.getheader("Content-Type") == "application/json"
    assert links_count(server) == 1  # tables intact


@pytest.mark.parametrize("title", ["a\x00b", "a\x1bb", "bell\x07", "x" * 101, 5, ["t"], {"a": 1}])
def test_bad_titles_are_400(server, title):
    resp, _ = call(server, "POST", "/api/links", {"url": "https://example.com", "title": title})
    assert resp.status == 400 and links_count(server) == 0


def test_the_page_escapes_every_stored_value_it_renders():
    assert "esc(l.code)" in PAGE and "esc(l.title" in PAGE and "esc(l.url)" in PAGE
    assert "innerHTML" in PAGE and "textContent" in PAGE
    assert "eval(" not in PAGE and "document.write" not in PAGE


def test_the_operator_page_escapes_values():
    report = {
        "window_minutes": 5, "total_requests": 1, "series": [{
            "minute": "<script>x</script>", "requests": 1, "failure_rate": 0.0,
            "p50": 1.0, "p90": 1.0, "p99": 1.0, "p100": 1.0}],
        "cache": {"hit_ratio": None}, "click_pipeline": {"lag_seconds": 0, "dropped": 0,
        "failed_batches": 0}, "storage": {"shards": 1, "read_replicas_per_shard": 0,
        "separate_analytics_store": False},
    }  # fmt: skip
    page = operator_page(report)
    assert "<script>x</script>" not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize(
    "alias",
    ["a' OR '1'='1", "x'; DROP TABLE links;--", "<script>", "../../etc/passwd", "a" * 5000,
     "%00", "a%0d%0aSet-Cookie:x=1", "‮"],
)  # fmt: skip
def test_alias_check_handles_hostile_names(server, alias):
    resp, data = call(server, "GET", "/api/aliases/" + quote(alias, safe="%"))
    assert resp.status in (200, 404)
    if resp.status == 200:
        body = json.loads(data)
        assert body["available"] is False and body["reason"] in ("invalid", "reserved")
        assert len(data) < 400  # a 5000-character name is not echoed back in full


@pytest.mark.parametrize(
    "query",
    ["limit=1;DROP%20TABLE%20links", "limit=-1", "limit=0", "limit=99999999", "limit=abc",
     "limit=1%27%20OR%201=1", "limit=%00", "limit=1e9", "limit[]=1", "limit=" + "9" * 400],
)  # fmt: skip
def test_list_parameters_never_error_and_are_bounded(server, query):
    for i in range(3):
        call(server, "POST", "/api/links", {"url": f"https://example.com/{i}"})
    resp, data = call(server, "GET", "/api/links?" + query)
    assert resp.status == 200 and 1 <= len(json.loads(data)["links"]) <= 100
    assert links_count(server) == 3


@pytest.mark.parametrize(
    "query", ["minutes=0", "minutes=-5", "minutes=999999999", "minutes=x", "minutes=1;DROP", ""]
)
def test_operator_report_parameters_are_bounded(server, query):
    resp, data = call(server, "GET", "/api/operator/report?" + query)
    assert resp.status == 200 and 1 <= json.loads(data)["window_minutes"] <= 1440
    assert call(server, "GET", "/operator?" + query)[0].status == 200


def test_hostile_urls_are_refused_on_the_version_two_create_too(server):
    for url in ["http:// + delete * from 1", "http://x.com/a\r\nSet-Cookie: p=1", "javascript:1",
                "http://u:p@example.com/", "http://x.com\\@evil.com"]:  # fmt: skip
        assert call(server, "POST", "/api/links", {"url": url, "title": "t"})[0].status == 400
    assert links_count(server) == 0


def test_sql_in_a_valid_url_survives_sharding_and_the_cache(server):
    url = "http://x.com/?id=1'/**/OR/**/'1'='1';--"
    code = json.loads(call(server, "POST", "/api/links", {"url": url})[1])["code"]
    for _ in range(2):  # second read comes from the cache
        resp, _ = call(server, "GET", "/" + code)
        assert resp.status == 302 and resp.getheader("Location") == url
    assert links_count(server) == 1


def test_a_bad_row_in_any_shard_is_never_sent_as_a_header(server):
    code = json.loads(call(server, "POST", "/api/links", {"url": "https://example.com"})[1])["code"]
    shard = server.store._shard(code)
    shard.db.execute(
        "UPDATE links SET url=? WHERE code=?", ("http://x.com/a\r\nSet-Cookie: p=1", code)
    )
    server.store.cache = type(server.store.cache)(0, 1)
    resp, _ = call(server, "GET", "/" + code)
    assert resp.status == 404 and resp.getheader("Set-Cookie") is None


def test_hostile_clicks_through_the_async_pipeline_do_not_hurt_the_report(server):
    code = json.loads(call(server, "POST", "/api/links", {"url": "https://example.com"})[1])["code"]
    for ua in ["'; DROP TABLE clicks;--", "<script>", "\t\x01 odd", "u" * 9000]:
        resp, _ = call(server, "GET", "/" + code, headers={"User-Agent": ua})
        assert resp.status == 302
    stats = json.loads(call(server, "GET", f"/api/links/{code}/stats")[1])
    assert stats["total_clicks"] == 4
    rep = json.loads(call(server, "GET", "/api/operator/report")[1])
    assert rep["click_pipeline"]["failed_batches"] == 0
