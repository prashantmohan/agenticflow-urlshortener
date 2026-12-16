"""HTTP API and a small web page (standard library only)."""

from __future__ import annotations

import json
import re
import secrets
import sys
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from .analytics import browser_of, device_of, referrer_host, visitor_hash
from .codes import valid_alias
from .store import CodeTaken, Store
from .validate import safe_host_header, url_error, valid_url  # noqa: F401 - valid_url re-exported

MAX_BODY = 8192
MAX_UA = 512
MAX_REFERER = 2048
CODE_CHARS = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
HTML_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}

PAGE = """<!doctype html><meta charset="utf-8"><title>Shortener</title>
<style>body{font:16px system-ui;max-width:34rem;margin:3rem auto;padding:0 1rem}
input,button{font:inherit;padding:.5rem}input{width:70%}</style>
<h1>Shorten a link</h1>
<form id="f"><input id="u" placeholder="https://example.com/long/path" required>
<button>Shorten</button></form><p id="out"></p>
<script>
document.getElementById('f').onsubmit = async (e) => {
  e.preventDefault();
  const r = await fetch('/api/links', {method: 'POST',
    body: JSON.stringify({url: document.getElementById('u').value})});
  const j = await r.json();
  document.getElementById('out').textContent = r.ok ? j.short_url : j.error;
};
</script>"""


def make_handler(store: Store, secret: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 15  # a client that stalls mid-request cannot hold a thread forever

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        # ---- plumbing -------------------------------------------------------------
        def _send(
            self,
            status: int,
            body: bytes,
            ctype: str = "application/json",
            headers: dict[str, str] | None = None,
        ) -> int:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return status

        def _json(self, status: int, payload: dict[str, Any]) -> int:
            return self._send(status, json.dumps(payload).encode())

        def _timed(self, route: str, fn: Any) -> None:
            started = time.perf_counter()
            status = 500
            try:
                status = fn()
            except Exception:  # noqa: BLE001 - never leak a trace to the client
                status = self._json(500, {"error": "internal error"})
            finally:
                store.record_request(route, status, (time.perf_counter() - started) * 1000)

        # ---- routes ---------------------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path
            except ValueError:  # e.g. an unterminated IPv6 literal in the request target
                self._timed("bad", lambda: self._json(400, {"error": "bad request"}))
                return
            if path == "/":
                self._timed("home", self._home)
            elif path == "/healthz":
                self._timed("health", lambda: self._json(200, {"status": "ok"}))
            elif path == "/api/metrics":
                self._timed("metrics", lambda: self._json(200, store.platform_metrics()))
            elif path.startswith("/api/links/") and path.endswith("/stats"):
                code = path[len("/api/links/") : -len("/stats")]
                self._timed("stats", lambda: self._stats(code))
            elif path.startswith("/api/"):
                self._timed("api", lambda: self._json(404, {"error": "not found"}))
            else:
                self._timed("redirect", lambda: self._redirect(path.lstrip("/")))

        def _home(self) -> int:
            return self._send(200, PAGE.encode(), "text/html", HTML_HEADERS)

        def do_POST(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path
            except ValueError:
                self._timed("bad", lambda: self._json(400, {"error": "bad request"}))
                return
            if path == "/api/links":
                self._timed("create", self._create)
            else:
                self._timed("api", lambda: self._json(404, {"error": "not found"}))

        def _create(self) -> int:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self.close_connection = True
                return self._json(400, {"error": "invalid Content-Length"})
            if length < 0:
                self.close_connection = True
                return self._json(400, {"error": "invalid Content-Length"})
            if length > MAX_BODY:
                self.close_connection = True  # the unread body would corrupt the next request
                return self._json(413, {"error": "body too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, RecursionError):
                return self._json(400, {"error": "body must be JSON"})
            if not isinstance(body, dict):
                return self._json(400, {"error": "body must be a JSON object"})
            problem = url_error(body.get("url"))
            if problem:
                return self._json(400, {"error": problem})
            alias = body.get("alias")
            if alias is not None and not (isinstance(alias, str) and valid_alias(alias)):
                return self._json(400, {"error": "alias must be 3-32 letters, digits, - or _"})
            expires_in = body.get("expires_in")
            if expires_in is not None and not (
                isinstance(expires_in, (int, float))
                and not isinstance(expires_in, bool)
                and 0 < expires_in < 10 * 365 * 86400
            ):
                return self._json(400, {"error": "expires_in must be positive seconds"})
            try:
                link = store.create_link(body["url"], alias, expires_in)
            except CodeTaken:
                return self._json(409, {"error": "alias already taken"})
            host = safe_host_header(self.headers.get("Host"))
            link["short_url"] = f"http://{host}/{link['code']}"
            return self._json(201, link)

        def _redirect(self, code: str) -> int:
            if not CODE_CHARS.match(code):
                return self._json(404, {"error": "unknown code"})
            link = store.get_link(code)
            if link is None:
                return self._json(404, {"error": "unknown code"})
            if link["expires_at"] and link["expires_at"] < time.time():
                return self._json(410, {"error": "link expired"})
            if url_error(link["url"]):  # a row stored before validation existed is never sent
                return self._json(404, {"error": "link destination is not valid"})
            try:  # analytics must never break a redirect
                ua = self.headers.get("User-Agent", "")[:MAX_UA]
                day = datetime.now(UTC).strftime("%Y-%m-%d")
                store.record_click(
                    code,
                    referrer_host(self.headers.get("Referer", "")[:MAX_REFERER])[:255],
                    device_of(ua),
                    browser_of(ua),
                    visitor_hash(self.client_address[0], ua, day, secret),
                )
            except Exception:  # noqa: BLE001
                pass
            return self._send(302, b"", headers={"Location": link["url"]})

        def _stats(self, code: str) -> int:
            if not CODE_CHARS.match(code):
                return self._json(404, {"error": "unknown code"})
            stats = store.link_stats(code)
            if stats is None:
                return self._json(404, {"error": "unknown code"})
            return self._json(200, stats)

    return Handler


class QuietServer(ThreadingHTTPServer):
    """A client that resets or times out is routine, so it does not print a traceback."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_server(host: str, port: int, db_path: str = ":memory:") -> ThreadingHTTPServer:
    store = Store(db_path)
    server = QuietServer((host, port), make_handler(store, secrets.token_hex(16)))
    server.daemon_threads = True
    server.store = store  # type: ignore[attr-defined]
    return server
