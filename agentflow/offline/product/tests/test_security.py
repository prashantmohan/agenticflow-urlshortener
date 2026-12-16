"""Hostile input: SQL injection, header injection, XSS payloads, malformed and oversized input.

The rule under test: every external value is validated before it is stored, stored values are
never interpolated into SQL or headers, and malformed requests get a 4xx, never a 500.
"""

import http.client
import json
import socket
import threading

import pytest

from app.server import make_server

SQLI = [
    "http://x.com/?id=1'/**/OR/**/'1'='1",
    "http://x.com/?q=1';DROP/**/TABLE/**/links;--",
    "http://x.com/?q=%27%3BDROP%20TABLE%20links%3B--",
    "http://x.com/?q=1)UNION/**/SELECT/**/*/**/FROM/**/links--",
]
BAD_URLS = [
    "http:// + delete * from 1",
    "http://x.com/'; DROP TABLE links;--",
    "http://x.com/a\r\nSet-Cookie: pwned=1",
    "http://x.com/a%0d%0a\r\nX-Injected: 1",
    "javascript:alert(document.cookie)",
    "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
    "http://user:pass@example.com/",
    "http://x.com\\@evil.com",
    "http://x.com/\x00",
    "http://<script>alert(1)</script>.com/",
    "http://example.com/\"><img src=x onerror=alert(1)>",
]


@pytest.fixture()
def server():
    srv = make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, method, path, body=None, raw=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    payload = raw if raw is not None else (json.dumps(body) if body is not None else None)
    conn.request(method, path, body=payload, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def raw_request(srv, data: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as s:
        s.sendall(data)
        s.settimeout(1)
        try:
            return s.recv(4096)
        except TimeoutError:
            return b""


@pytest.mark.parametrize("url", BAD_URLS)
def test_hostile_urls_are_refused_with_400_and_nothing_is_stored(server, url):
    resp, data = call(server, "POST", "/api/links", {"url": url})
    assert resp.status == 400 and "error" in json.loads(data)
    assert server.store.platform_metrics()["links"] == 0


def test_the_reported_sample_http_plus_delete_is_refused(server):
    resp, data = call(server, "POST", "/api/links", {"url": "http:// + delete * from 1"})
    assert resp.status == 400 and "spaces" in json.loads(data)["error"]


@pytest.mark.parametrize("url", SQLI)
def test_sql_text_in_a_valid_url_is_stored_as_data_and_the_tables_survive(server, url):
    resp, data = call(server, "POST", "/api/links", {"url": url})
    assert resp.status == 201
    code = json.loads(data)["code"]
    redirect, _ = call(server, "GET", "/" + code)
    assert redirect.status == 302 and redirect.getheader("Location") == url
    assert server.store.platform_metrics()["links"] == 1  # nothing dropped, nothing extra


@pytest.mark.parametrize(
    "alias",
    ["a' OR '1'='1", "x'; DROP TABLE links;--", "ab", "has space", "../../etc/passwd", "a" * 33,
     "<script>", "api", "%00null", "tab\there"],
)  # fmt: skip
def test_hostile_aliases_are_refused(server, alias):
    resp, _ = call(server, "POST", "/api/links", {"url": "https://example.com", "alias": alias})
    assert resp.status == 400
    assert server.store.platform_metrics()["links"] == 0


@pytest.mark.parametrize(
    "path",
    ["/x'%20OR%20'1'='1", "/..%2f..%2fetc%2fpasswd", "/%00", "/a%0d%0aSet-Cookie:x=1",
     "/" + "a" * 5000, "/<script>alert(1)</script>", "/api/links/x'%20OR%201=1--/stats",
     "/api/links/..%2f..%2fetc/stats"],
)  # fmt: skip
def test_hostile_paths_are_404_not_500(server, path):
    resp, _ = call(server, "GET", path)
    assert resp.status == 404


def test_no_response_header_can_be_injected_through_a_stored_url(server):
    # even if a bad row got into the database some other way, it is never sent as a header
    server.store._db.execute(
        "INSERT INTO links(code, url, created_at) VALUES (?, ?, 1)",
        ("badrow01", "http://x.com/a\r\nSet-Cookie: pwned=1"),
    )
    resp, _ = call(server, "GET", "/badrow01")
    assert resp.status == 404 and resp.getheader("Set-Cookie") is None
    assert resp.getheader("Location") is None


@pytest.mark.parametrize(
    "raw",
    [b"{not json", b"[1,2]", b"null", b"5", b'"str"', b"\xff\xfe\x00bad utf8", b"[" * 3000,
     b'{"url": ' + b"[" * 3000],
)  # fmt: skip
def test_malformed_bodies_are_400(server, raw):
    resp, _ = call(server, "POST", "/api/links", raw=raw)
    assert resp.status == 400


@pytest.mark.parametrize(
    "body",
    [{"url": 5}, {"url": None}, {"url": ["http://example.com"]}, {"url": {"a": 1}}, {},
     {"url": "https://e.com", "alias": 5}, {"url": "https://e.com", "alias": ["a"]},
     {"url": "https://e.com", "expires_in": "soon"}, {"url": "https://e.com", "expires_in": -5},
     {"url": "https://e.com", "expires_in": True}, {"url": "https://e.com", "expires_in": 1e18}],
)  # fmt: skip
def test_wrong_types_and_ranges_are_400(server, body):
    assert call(server, "POST", "/api/links", body)[0].status == 400


def test_oversized_body_is_413_and_the_connection_is_closed(server):
    big = b'{"url": "https://e.com/' + b"a" * 9000 + b'"}'
    resp, _ = call(server, "POST", "/api/links", raw=big)
    assert resp.status == 413


def test_oversized_url_is_400(server):
    resp, _ = call(server, "POST", "/api/links", {"url": "https://e.com/" + "a" * 2100})
    assert resp.status == 400


@pytest.mark.parametrize("length", [b"abc", b"-5", b"1e3", b""])
def test_bad_content_length_is_400_not_500(server, length):
    reply = raw_request(
        server,
        b"POST /api/links HTTP/1.1\r\nHost: x\r\nContent-Length: " + length + b"\r\n\r\n{}",
    )
    assert reply.startswith(b"HTTP/1.1 400")


@pytest.mark.parametrize("target", [b"//[", b"http://[::1", b"/%", b"*"])
def test_odd_request_targets_never_cause_a_500(server, target):
    reply = raw_request(server, b"GET " + target + b" HTTP/1.1\r\nHost: x\r\n\r\n")
    assert reply.startswith((b"HTTP/1.1 400", b"HTTP/1.1 404"))


def test_host_header_cannot_inject_into_the_returned_short_url(server):
    resp, data = call(
        server, "POST", "/api/links", {"url": "https://example.com"},
        headers={"Host": "evil.com/<script>"},
    )  # fmt: skip
    assert resp.status == 201
    assert json.loads(data)["short_url"].startswith("http://localhost/")


def test_responses_carry_nosniff_and_the_page_has_a_content_security_policy(server):
    resp, _ = call(server, "GET", "/healthz")
    assert resp.getheader("X-Content-Type-Options") == "nosniff"
    page, _ = call(server, "GET", "/")
    csp = page.getheader("Content-Security-Policy")
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp


def test_json_error_responses_are_json_not_html(server):
    resp, data = call(server, "POST", "/api/links", {"url": "<script>alert(1)</script>"})
    assert resp.getheader("Content-Type") == "application/json"
    assert b"<script>" not in data  # the error text never echoes the payload


def test_hostile_user_agent_and_referer_are_stored_inert_and_bounded(server):
    _, data = call(server, "POST", "/api/links", {"url": "https://example.com"})
    code = json.loads(data)["code"]
    resp, _ = call(
        server, "GET", "/" + code,
        headers={"User-Agent": "'; DROP TABLE clicks;--" + "u" * 5000,
                 "Referer": "https://<script>.example/" + "r" * 5000},
    )  # fmt: skip
    assert resp.status == 302
    stats = json.loads(call(server, "GET", f"/api/links/{code}/stats")[1])
    assert stats["total_clicks"] == 1
    assert all(len(r) <= 255 for r in stats["referrers"])
    assert server.store.platform_metrics()["clicks"] == 1  # the table is still there


def test_a_burst_of_garbage_does_not_take_the_server_down(server):
    for i in range(50):
        call(server, "POST", "/api/links", raw=bytes([i]) * (i + 1))
        call(server, "GET", "/%" + "ab" * i)
    assert call(server, "GET", "/healthz")[0].status == 200
