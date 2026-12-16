"""The business-customer layer on top of the shortener: sign-in, workspaces, roles and the web app
(OR-211 to OR-219). It subclasses the v2 handler, so the public redirect path is unchanged.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from collections import Counter
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import parse_qs, urlparse

from .accounts import (
    PERMISSIONS,
    ROLES,
    AccountStore,
    BadLogin,
    EmailTaken,
    Forbidden,
    Invalid,
    NotFound,
    Throttled,
    can,
)
from .codes import valid_alias
from .server import MAX_BODY, QuietServer, make_handler
from .store import CodeTaken, InvalidTitle, Store
from .ui import render_app
from .validate import safe_host_header, url_error

CODE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
COOKIE = "sid"
SECURE = os.environ.get("PORTAL_SECURE_COOKIES") == "1"


class ApiError(Exception):
    def __init__(self, status: int, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status, self.message, self.headers = status, message, headers or {}


def make_portal_handler(
    store: Store, accounts: AccountStore, secret: str
) -> type[BaseHTTPRequestHandler]:
    Base = make_handler(store, secret)  # noqa: N806

    class Handler(Base):  # type: ignore[valid-type, misc]
        # ---- plumbing ---------------------------------------------------------------------
        def _api_json(
            self, status: int, payload: Any, headers: dict[str, str] | None = None
        ) -> int:
            body = json.dumps(payload).encode()
            return self._send(
                status, body, "application/json", {"Cache-Control": "no-store", **(headers or {})}
            )

        def _token(self) -> str | None:
            for part in (self.headers.get("Cookie") or "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == COOKIE:
                    return value[:200]
            return None

        def _user(self) -> dict[str, Any]:
            user = accounts.user_for_token(self._token())
            if user is None:
                raise ApiError(401, "sign in required")
            return user

        def _same_origin(self) -> None:
            if self.headers.get("X-Portal") != "1":
                raise ApiError(403, "missing X-Portal header")
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != (self.headers.get("Host") or ""):
                raise ApiError(403, "cross-origin request refused")

        def _body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0:
                self.close_connection = True
                raise ApiError(400, "invalid Content-Length")
            if length > MAX_BODY:
                self.close_connection = True
                raise ApiError(413, "body too large")
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, RecursionError):
                raise ApiError(400, "body must be JSON") from None
            if not isinstance(body, dict):
                raise ApiError(400, "body must be a JSON object")
            return body

        def _need(self, user: dict[str, Any], action: str, *, own: bool = False) -> None:
            if not can(user["role"], action, own=own):
                raise ApiError(403, "your role cannot do this")

        @staticmethod
        def _id(text: str) -> int:
            if not text.isdigit() or len(text) > 12:
                raise ApiError(404, "not found")
            return int(text)

        def _dispatch(self, method: str, path: str, query: dict[str, list[str]]) -> int:
            parts = [p for p in path[len("/api/v1/") :].split("/") if p]
            try:
                if method != "GET":
                    self._same_origin()
                return self._route(method, parts, query)
            except ApiError as exc:
                return self._api_json(exc.status, {"error": exc.message}, exc.headers)
            except Invalid as exc:
                return self._api_json(400, {"error": str(exc)})
            except Forbidden as exc:
                return self._api_json(403, {"error": str(exc)})
            except NotFound as exc:
                return self._api_json(404, {"error": str(exc)})
            except EmailTaken:
                return self._api_json(409, {"error": "that email already has an account"})
            except Throttled as exc:
                return self._api_json(429, {"error": str(exc)}, {"Retry-After": str(exc.seconds)})
            except BadLogin as exc:
                return self._api_json(401, {"error": str(exc)})

        # ---- routes -----------------------------------------------------------------------
        def _route(self, method: str, parts: list[str], query: dict[str, list[str]]) -> int:  # noqa: C901
            if parts[:1] == ["auth"] and len(parts) == 2 and method == "POST":
                return self._auth(parts[1])
            user = self._user()
            if parts == ["me"] and method == "GET":
                return self._api_json(200, self._me(user))
            if parts == ["overview"] and method == "GET":
                return self._overview(user)
            if parts == ["links"]:
                if method == "GET":
                    return self._links(user, query)
                if method == "POST":
                    return self._create_for(user)
            if parts[:1] == ["links"] and len(parts) in (2, 3) and CODE.match(parts[1]):
                code = parts[1]
                if len(parts) == 2 and method == "GET":
                    return self._link(user, code)
                if len(parts) == 2 and method == "PATCH":
                    return self._patch(user, code)
                if len(parts) == 3 and parts[2] == "stats" and method == "GET":
                    return self._stats_for(user, code)
            if parts == ["members"]:
                if method == "GET":
                    self._need(user, "view_team")
                    return self._api_json(200, {"members": accounts.members(user["workspace_id"])})
                if method == "POST":
                    body = self._body()
                    made = accounts.add_member(
                        user, body.get("email"), body.get("name"), body.get("role")
                    )
                    return self._api_json(201, made)
            if parts[:1] == ["members"] and len(parts) == 2:
                uid = self._id(parts[1])
                if method == "PATCH":
                    return self._api_json(
                        200, accounts.set_role(user, uid, self._body().get("role"))
                    )
                if method == "DELETE":
                    accounts.remove_member(user, uid)
                    return self._api_json(200, {"removed": uid})
            if parts == ["activity"] and method == "GET":
                self._need(user, "view_activity")
                return self._api_json(200, {"events": accounts.activity(user["workspace_id"])})
            raise ApiError(404, "not found")

        def _auth(self, action: str) -> int:
            if action == "signup":
                body = self._body()
                accounts.signup(
                    body.get("email"), body.get("name"), body.get("password"), body.get("workspace")
                )
                return self._start_session(body.get("email"), body.get("password"), 201)
            if action == "login":
                body = self._body()
                return self._start_session(body.get("email"), body.get("password"), 200)
            if action == "logout":
                token = self._token()
                if token:
                    accounts.logout(token)
                gone = f"{COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
                return self._api_json(200, {"ok": True}, {"Set-Cookie": gone})
            raise ApiError(404, "not found")

        def _start_session(self, email: Any, password: Any, status: int) -> int:
            token = accounts.login(email, password)
            cookie = f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200"
            if SECURE:
                cookie += "; Secure"
            user = accounts.user_for_token(token)
            return self._api_json(status, self._me(user or {}), {"Set-Cookie": cookie})

        def _me(self, user: dict[str, Any]) -> dict[str, Any]:
            role = user.get("role", "viewer")
            return {
                "user": {
                    "id": user.get("id"),
                    "email": user.get("email"),
                    "name": user.get("name"),
                },
                "workspace": user.get("workspace"),
                "role": role,
                "can": {a: can(role, a) for a in PERMISSIONS},
                "matrix": {a: list(r) for a, r in PERMISSIONS.items()},
                "roles": list(ROLES),
            }

        def _short(self, code: str) -> str:
            return f"http://{safe_host_header(self.headers.get('Host'))}/{code}"

        def _view(self, row: dict[str, Any], *, with_clicks: bool) -> dict[str, Any] | None:
            link = store.get_link(row["code"])
            if link is None:
                return None
            out = {
                "code": row["code"],
                "short_url": self._short(row["code"]),
                "url": link["url"],
                "title": row["title"] or link.get("title"),
                "created_at": row["created"],
                "expires_at": link.get("expires_at"),
                "enabled": not row["disabled"],
                "owner": row["owner_email"],
                "own": False,
            }
            if with_clicks:
                stats = store.link_stats(row["code"]) or {}
                out["clicks"] = stats.get("total_clicks", 0)
            return out

        def _links(self, user: dict[str, Any], query: dict[str, list[str]]) -> int:
            self._need(user, "view_links")
            limit = self._int(query, "limit", 50, 1, 100)
            q = (query.get("q", [""])[0] or "")[:64]
            out = []
            for row in accounts.link_rows(user["workspace_id"], limit, q):
                view = self._view(row, with_clicks=True)
                if view:
                    view["own"] = row["user_id"] == user["id"]
                    out.append(view)
            return self._api_json(200, {"links": out})

        def _link(self, user: dict[str, Any], code: str) -> int:
            self._need(user, "view_links")
            row = accounts.link_row(user["workspace_id"], code)
            view = self._view(row, with_clicks=True) if row else None
            if not row or not view:
                raise ApiError(404, "unknown link")
            view["own"] = row["user_id"] == user["id"]
            return self._api_json(200, view)

        def _stats_for(self, user: dict[str, Any], code: str) -> int:
            self._need(user, "view_links")
            if accounts.link_row(user["workspace_id"], code) is None:
                raise ApiError(404, "unknown link")
            return self._api_json(200, store.link_stats(code) or {})

        def _create_for(self, user: dict[str, Any]) -> int:
            self._need(user, "create_link")
            body = self._body()
            problem = url_error(body.get("url"))
            if problem:
                raise ApiError(400, problem)
            alias = body.get("alias")
            if alias is not None and not (isinstance(alias, str) and valid_alias(alias)):
                raise ApiError(400, "alias must be 3-32 letters, digits, - or _")
            title = body.get("title")
            if title is not None and not isinstance(title, str):
                raise ApiError(400, "title must be text")
            expires_in = body.get("expires_in")
            if expires_in is not None and not (
                isinstance(expires_in, (int, float))
                and not isinstance(expires_in, bool)
                and 0 < expires_in < 10 * 365 * 86400
            ):
                raise ApiError(400, "expires_in must be positive seconds")
            try:
                link = store.create_link(body["url"], alias, expires_in, title)
            except CodeTaken:
                raise ApiError(409, "alias already taken") from None
            except InvalidTitle as exc:
                raise ApiError(400, str(exc)) from None
            accounts.register_link(user["workspace_id"], user, link["code"], link.get("title"))
            link["short_url"] = self._short(link["code"])
            return self._api_json(201, link)

        def _patch(self, user: dict[str, Any], code: str) -> int:
            body = self._body()
            kwargs: dict[str, Any] = {}
            if "title" in body:
                if body["title"] is not None and not isinstance(body["title"], str):
                    raise ApiError(400, "title must be text")
                kwargs["title"] = body["title"]
            if "enabled" in body:
                kwargs["enabled"] = body["enabled"]
            if not kwargs:
                raise ApiError(400, "nothing to change")
            accounts.update_link(user, code, **kwargs)
            return self._link(user, code)

        def _overview(self, user: dict[str, Any]) -> int:
            self._need(user, "view_links")
            rows = accounts.link_rows(user["workspace_id"], 200)
            total, per_day = 0, Counter()
            devices, referrers, top = Counter(), Counter(), []
            for row in rows:
                stats = store.link_stats(row["code"]) or {}
                clicks = stats.get("total_clicks", 0)
                total += clicks
                per_day.update(stats.get("clicks_by_day", {}))
                devices.update(stats.get("devices", {}))
                referrers.update(stats.get("referrers", {}))
                top.append({"code": row["code"], "title": row["title"], "clicks": clicks})
            top.sort(key=lambda t: t["clicks"], reverse=True)
            today = datetime.now(UTC).date()
            days = []
            for back in range(13, -1, -1):
                day = (today.fromordinal(today.toordinal() - back)).isoformat()
                days.append({"day": day, "clicks": per_day.get(day, 0)})
            return self._api_json(
                200,
                {
                    "links": len(rows),
                    "active_links": sum(1 for r in rows if not r["disabled"]),
                    "clicks": total,
                    "members": len(accounts.members(user["workspace_id"])),
                    "days": days,
                    "top": top[:5],
                    "devices": dict(devices.most_common(5)),
                    "referrers": dict(referrers.most_common(5)),
                },
            )

        # ---- routing into the base handler -----------------------------------------------
        def _portal_path(self, path: str) -> bool:
            return path.startswith("/api/v1/")

        def do_GET(self) -> None:  # noqa: N802
            try:
                url = urlparse(self.path)
                path, query = url.path, parse_qs(url.query)
            except ValueError:
                return super().do_GET()
            if path in ("/app", "/app/"):
                return self._timed("app", self._app_page)
            if self._portal_path(path):
                return self._timed("portal", lambda: self._dispatch("GET", path, query))
            return super().do_GET()

        def do_POST(self) -> None:  # noqa: N802
            self._mutating("POST")

        def do_PATCH(self) -> None:  # noqa: N802
            self._mutating("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._mutating("DELETE")

        def _mutating(self, method: str) -> None:
            try:
                path = urlparse(self.path).path
            except ValueError:
                return self._timed("bad", lambda: self._json(400, {"error": "bad request"}))
            if self._portal_path(path):
                return self._timed("portal", lambda: self._dispatch(method, path, {}))
            if method == "POST":
                return super().do_POST()
            self._timed("api", lambda: self._json(405, {"error": "method not allowed"}))

        def _app_page(self) -> int:
            nonce = secrets.token_urlsafe(16)
            csp = (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; "
                "frame-ancestors 'none'"
            )
            return self._send(
                200,
                render_app(nonce).encode(),
                "text/html; charset=utf-8",
                {"Content-Security-Policy": csp, "Cache-Control": "no-store"},
            )

        def _redirect(self, code: str) -> int:
            if CODE.match(code) and accounts.is_disabled(code):
                return self._json(410, {"error": "link disabled"})
            return super()._redirect(code)

    return Handler


def make_portal_server(
    host: str, port: int, db_path: str = ":memory:", *, accounts_path: str = ":memory:", **opts: Any
) -> Any:
    store = Store(db_path, **opts)
    accounts = AccountStore(accounts_path)
    server = QuietServer((host, port), make_portal_handler(store, accounts, secrets.token_hex(16)))
    server.daemon_threads = True
    server.request_queue_size = 256
    server.store = store  # type: ignore[attr-defined]
    server.accounts = accounts  # type: ignore[attr-defined]
    return server


__all__ = ["make_portal_handler", "make_portal_server"]
