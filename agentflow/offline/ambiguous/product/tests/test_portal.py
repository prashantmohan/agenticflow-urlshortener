import http.client
import json
import re
import threading

import pytest

from app.accounts import PERMISSIONS, ROLES, can, may_manage
from app.portal import make_portal_server
from app.ui import render_app


class Client:
    def __init__(self, srv):
        self.port = srv.server_address[1]
        self.cookie = None

    def call(self, method, path, body=None, headers=None, raw=None, auth=True):
        hdrs = {"X-Portal": "1", "Content-Type": "application/json", **(headers or {})}
        if auth and self.cookie:
            hdrs["Cookie"] = self.cookie
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        conn.request(method, path, data, hdrs)
        resp = conn.getresponse()
        text = resp.read()
        conn.close()
        sc = resp.getheader("Set-Cookie")
        if sc and "sid=" in sc and "Max-Age=0" not in sc:
            self.cookie = sc.split(";")[0]
        try:
            payload = json.loads(text)
        except ValueError:
            payload = text
        return resp, payload


@pytest.fixture()
def server(tmp_path):
    srv = make_portal_server(
        "127.0.0.1", 0, str(tmp_path / "s.db"), accounts_path=str(tmp_path / "acc.db"), shards=1
    )
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()
    srv.store.close()


PW = "correct horse battery"


def owner(srv, email="owner@acme.test", ws="Acme"):
    c = Client(srv)
    resp, me = c.call(
        "POST",
        "/api/v1/auth/signup",
        {"email": email, "name": "Olive", "password": PW, "workspace": ws},
    )
    assert resp.status == 201, me
    return c


def team(srv):
    """An owner plus one member of every other role, each with their own signed-in client."""
    o = owner(srv)
    clients = {"owner": o}
    for role in ("admin", "editor", "viewer"):
        resp, made = o.call(
            "POST",
            "/api/v1/members",
            {"email": f"{role}@acme.test", "name": role.title(), "role": role},
        )
        assert resp.status == 201, made
        c = Client(srv)
        resp, _ = c.call(
            "POST",
            "/api/v1/auth/login",
            {"email": f"{role}@acme.test", "password": made["temporary_password"]},
        )
        assert resp.status == 200
        clients[role] = c
    return clients


# ---- pure rules -------------------------------------------------------------------------------
def test_matrix_is_the_single_authority():
    assert set(ROLES) == {"owner", "admin", "editor", "viewer"}
    assert can("viewer", "view_links") and not can("viewer", "create_link")
    assert can("editor", "create_link") and not can("editor", "edit_any")
    assert can("editor", "edit_own") and not can("viewer", "edit_own")
    assert can("admin", "manage_members") and not can("editor", "manage_members")
    assert not can("nobody", "view_links")
    assert not can("owner", "no_such_action")
    assert may_manage("owner", "owner") and may_manage("owner", "viewer", "owner")
    assert not may_manage("admin", "owner") and not may_manage("admin", "viewer", "owner")
    assert may_manage("admin", "editor", "viewer")
    assert not may_manage("editor", "viewer")


# ---- sign-up, sign-in, sessions --------------------------------------------------------------
def test_signup_creates_owner_and_cookie_is_hardened(server):
    c = Client(server)
    resp, me = c.call(
        "POST",
        "/api/v1/auth/signup",
        {"email": "A@Acme.test", "name": "Ann", "password": PW, "workspace": "W"},
    )
    cookie = resp.getheader("Set-Cookie")
    assert resp.status == 201 and me["role"] == "owner" and me["user"]["email"] == "a@acme.test"
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    assert "password" not in json.dumps(me)


def test_duplicate_email_and_weak_password_and_bad_input(server):
    owner(server)
    c = Client(server)
    body = {"email": "owner@acme.test", "name": "x", "password": PW, "workspace": "W"}
    assert c.call("POST", "/api/v1/auth/signup", body)[0].status == 409
    assert (
        c.call("POST", "/api/v1/auth/signup", {**body, "email": "n@x.test", "password": "short"})[
            0
        ].status
        == 400
    )
    assert c.call("POST", "/api/v1/auth/signup", {**body, "email": "not-an-email"})[0].status == 400
    assert c.call("POST", "/api/v1/auth/signup", {**body, "email": 5})[0].status == 400
    assert c.call("POST", "/api/v1/auth/signup", {**body, "workspace": ""})[0].status == 400


def test_wrong_password_and_unknown_email_look_the_same(server):
    owner(server)
    c = Client(server)
    r1, p1 = c.call(
        "POST", "/api/v1/auth/login", {"email": "owner@acme.test", "password": "wrong-password-1"}
    )
    r2, p2 = c.call(
        "POST", "/api/v1/auth/login", {"email": "ghost@acme.test", "password": "wrong-password-1"}
    )
    assert r1.status == r2.status == 401 and p1 == p2


def test_login_is_throttled_after_repeated_failures(server):
    owner(server)
    c = Client(server)
    for _ in range(5):
        assert (
            c.call(
                "POST",
                "/api/v1/auth/login",
                {"email": "owner@acme.test", "password": "nope-nope-nope"},
            )[0].status
            == 401
        )
    resp, _ = c.call("POST", "/api/v1/auth/login", {"email": "owner@acme.test", "password": PW})
    assert resp.status == 429 and int(resp.getheader("Retry-After")) > 0


def test_logout_ends_the_session_and_anonymous_calls_get_401(server):
    c = owner(server)
    assert c.call("GET", "/api/v1/me")[0].status == 200
    old = c.cookie
    assert c.call("POST", "/api/v1/auth/logout", {})[0].status == 200
    stale = Client(server)
    stale.cookie = old
    assert stale.call("GET", "/api/v1/me")[0].status == 401
    for path in (
        "/api/v1/me",
        "/api/v1/links",
        "/api/v1/members",
        "/api/v1/overview",
        "/api/v1/activity",
    ):
        assert Client(server).call("GET", path)[0].status == 401


def test_garbage_cookie_is_just_signed_out(server):
    c = Client(server)
    c.cookie = "sid=" + "A" * 500
    assert c.call("GET", "/api/v1/me")[0].status == 401


# ---- permission matrix over HTTP --------------------------------------------------------------
ACTIONS = {
    "view_links": lambda c, ctx: c.call("GET", "/api/v1/links"),
    "create_link": lambda c, ctx: c.call(
        "POST", "/api/v1/links", {"url": "https://example.com/new"}
    ),
    "view_team": lambda c, ctx: c.call("GET", "/api/v1/members"),
    "manage_members": lambda c, ctx: c.call(
        "POST", "/api/v1/members", {"email": f"n{id(c)}@acme.test", "name": "N", "role": "viewer"}
    ),
    "view_activity": lambda c, ctx: c.call("GET", "/api/v1/activity"),
    "edit_any": lambda c, ctx: c.call(
        "PATCH", f"/api/v1/links/{ctx['link']}", {"title": "changed"}
    ),
}


@pytest.mark.parametrize("action", sorted(ACTIONS))
def test_every_role_gets_exactly_what_the_matrix_says(server, action):
    clients = team(server)
    resp, link = clients["owner"].call(
        "POST", "/api/v1/links", {"url": "https://example.com/owned"}
    )
    ctx = {"link": link["code"]}
    for role, c in clients.items():
        resp, payload = ACTIONS[action](c, ctx)
        expected = can(role, action)
        assert (resp.status < 300) is expected, (role, action, resp.status, payload)
        if not expected:
            assert resp.status == 403


def test_me_reports_the_same_matrix_the_server_enforces(server):
    clients = team(server)
    for role, c in clients.items():
        _, me = c.call("GET", "/api/v1/me")
        assert me["role"] == role
        assert me["can"] == {a: can(role, a) for a in PERMISSIONS}
        assert me["matrix"] == {a: list(r) for a, r in PERMISSIONS.items()}


def test_editor_may_change_own_links_but_not_others(server):
    clients = team(server)
    _, mine = clients["editor"].call(
        "POST", "/api/v1/links", {"url": "https://example.com/e", "title": "mine"}
    )
    _, theirs = clients["owner"].call("POST", "/api/v1/links", {"url": "https://example.com/o"})
    ed = clients["editor"]
    assert ed.call("PATCH", f"/api/v1/links/{mine['code']}", {"title": "renamed"})[0].status == 200
    assert ed.call("PATCH", f"/api/v1/links/{theirs['code']}", {"title": "x"})[0].status == 403
    assert (
        clients["admin"]
        .call("PATCH", f"/api/v1/links/{mine['code']}", {"enabled": False})[0]
        .status
        == 200
    )
    assert (
        clients["viewer"].call("PATCH", f"/api/v1/links/{mine['code']}", {"title": "x"})[0].status
        == 403
    )


def test_disabled_link_stops_redirecting_and_can_be_enabled(server):
    clients = team(server)
    _, link = clients["owner"].call(
        "POST", "/api/v1/links", {"url": "https://example.com/t", "alias": "promo-1"}
    )
    anon = Client(server)
    assert anon.call("GET", "/promo-1", auth=False)[0].status == 302
    clients["owner"].call("PATCH", "/api/v1/links/promo-1", {"enabled": False})
    assert anon.call("GET", "/promo-1", auth=False)[0].status == 410
    clients["owner"].call("PATCH", "/api/v1/links/promo-1", {"enabled": True})
    assert anon.call("GET", "/promo-1", auth=False)[0].status == 302


# ---- member management rules ------------------------------------------------------------------
def member_id(c, email):
    _, data = c.call("GET", "/api/v1/members")
    return next(m["id"] for m in data["members"] if m["email"] == email)


def test_admin_cannot_touch_owners_or_create_them(server):
    clients = team(server)
    admin, own = clients["admin"], clients["owner"]
    oid = member_id(own, "owner@acme.test")
    assert admin.call("PATCH", f"/api/v1/members/{oid}", {"role": "viewer"})[0].status == 403
    assert admin.call("DELETE", f"/api/v1/members/{oid}")[0].status == 403
    vid = member_id(own, "viewer@acme.test")
    assert admin.call("PATCH", f"/api/v1/members/{vid}", {"role": "owner"})[0].status == 403
    assert (
        admin.call(
            "POST", "/api/v1/members", {"email": "o2@acme.test", "name": "O", "role": "owner"}
        )[0].status
        == 403
    )
    assert admin.call("PATCH", f"/api/v1/members/{vid}", {"role": "editor"})[0].status == 200


def test_last_owner_cannot_be_demoted_or_removed(server):
    o = owner(server)
    oid = member_id(o, "owner@acme.test")
    assert o.call("PATCH", f"/api/v1/members/{oid}", {"role": "admin"})[0].status == 403
    assert o.call("DELETE", f"/api/v1/members/{oid}")[0].status == 403
    resp, made = o.call(
        "POST", "/api/v1/members", {"email": "o2@acme.test", "name": "Two", "role": "owner"}
    )
    assert resp.status == 201
    assert o.call("PATCH", f"/api/v1/members/{oid}", {"role": "admin"})[0].status == 200


def test_removed_member_loses_access_and_cannot_remove_self(server):
    clients = team(server)
    own = clients["owner"]
    eid = member_id(own, "editor@acme.test")
    assert clients["editor"].call("GET", "/api/v1/links")[0].status == 200
    assert own.call("DELETE", f"/api/v1/members/{eid}")[0].status == 200
    assert clients["editor"].call("GET", "/api/v1/links")[0].status in (401, 403)
    aid = member_id(own, "admin@acme.test")
    assert clients["admin"].call("DELETE", f"/api/v1/members/{aid}")[0].status == 403


def test_invalid_role_and_member_ids(server):
    o = owner(server)
    assert (
        o.call("POST", "/api/v1/members", {"email": "a@acme.test", "name": "A", "role": "god"})[
            0
        ].status
        == 400
    )
    assert (
        o.call("POST", "/api/v1/members", {"email": "a@acme.test", "name": "A", "role": 5})[
            0
        ].status
        == 400
    )
    assert o.call("PATCH", "/api/v1/members/99999", {"role": "viewer"})[0].status == 404
    assert o.call("PATCH", "/api/v1/members/abc", {"role": "viewer"})[0].status == 404
    assert o.call("DELETE", "/api/v1/members/" + "9" * 40)[0].status == 404


def test_temporary_password_is_shown_once_and_never_listed(server):
    o = owner(server)
    resp, made = o.call(
        "POST", "/api/v1/members", {"email": "n@acme.test", "name": "New", "role": "editor"}
    )
    assert made["temporary_password"] and len(made["temporary_password"]) >= 12
    _, listing = o.call("GET", "/api/v1/members")
    assert made["temporary_password"] not in json.dumps(listing)
    assert "pw" not in json.dumps(listing) and "salt" not in json.dumps(listing)


# ---- isolation --------------------------------------------------------------------------------
def test_workspaces_cannot_see_each_other(server):
    a = owner(server, "a@one.test", "One")
    b = owner(server, "b@two.test", "Two")
    _, link = a.call("POST", "/api/v1/links", {"url": "https://example.com/a", "alias": "only-one"})
    assert b.call("GET", "/api/v1/links/only-one")[0].status == 404
    assert b.call("GET", "/api/v1/links/only-one/stats")[0].status == 404
    assert b.call("PATCH", "/api/v1/links/only-one", {"enabled": False})[0].status == 404
    _, listing = b.call("GET", "/api/v1/links")
    assert listing["links"] == []
    _, members = b.call("GET", "/api/v1/members")
    assert [m["email"] for m in members["members"]] == ["b@two.test"]
    uid = member_id(a, "a@one.test")
    assert b.call("PATCH", f"/api/v1/members/{uid}", {"role": "viewer"})[0].status in (403, 404)
    _, act = b.call("GET", "/api/v1/activity")
    assert "only-one" not in json.dumps(act)


def test_overview_counts_only_own_workspace(server):
    a = owner(server, "a@one.test", "One")
    b = owner(server, "b@two.test", "Two")
    for i in range(3):
        a.call("POST", "/api/v1/links", {"url": f"https://example.com/{i}"})
    _, oa = a.call("GET", "/api/v1/overview")
    _, ob = b.call("GET", "/api/v1/overview")
    assert oa["links"] == 3 and ob["links"] == 0 and len(oa["days"]) == 14


# ---- audit ------------------------------------------------------------------------------------
def test_activity_records_who_did_what_and_is_role_gated(server):
    clients = team(server)
    clients["editor"].call(
        "POST", "/api/v1/links", {"url": "https://example.com/z", "alias": "audited-1"}
    )
    _, act = clients["owner"].call("GET", "/api/v1/activity")
    text = json.dumps(act)
    assert "link.created" in text and "audited-1" in text and "editor@acme.test" in text
    assert "member.added" in text
    assert clients["editor"].call("GET", "/api/v1/activity")[0].status == 403


# ---- request safety ---------------------------------------------------------------------------
def test_state_changes_need_the_portal_header_and_same_origin(server):
    c = owner(server)
    body = {"url": "https://example.com/x"}
    resp, _ = c.call("POST", "/api/v1/links", body, headers={"X-Portal": "0"})
    assert resp.status == 403
    resp, _ = c.call("POST", "/api/v1/links", body, headers={"Origin": "http://evil.example"})
    assert resp.status == 403
    resp, _ = c.call(
        "POST", "/api/v1/links", body, headers={"Origin": f"http://127.0.0.1:{c.port}"}
    )
    assert resp.status == 201


@pytest.mark.parametrize(
    "raw",
    [b"not json", b"[]", b'"str"', b"null", b"{" * 5000, b'{"url": ' + b"[" * 2000],
)
def test_malformed_bodies_are_400_never_500(server, raw):
    c = owner(server)
    for method, path in [
        ("POST", "/api/v1/links"),
        ("POST", "/api/v1/members"),
        ("POST", "/api/v1/auth/login"),
        ("PATCH", "/api/v1/links/abc"),
    ]:
        resp, _ = c.call(method, path, raw=raw)
        assert resp.status in (400, 404), (method, path, resp.status)


def test_hostile_values_are_rejected_cleanly(server):
    c = owner(server)
    cases = [
        {"url": "javascript:alert(1)"},
        {"url": "http:// + delete * from 1"},
        {"url": "https://example.com", "alias": "a b"},
        {"url": "https://example.com", "title": ["x"]},
        {"url": "https://example.com", "expires_in": True},
        {"url": "https://example.com", "expires_in": -5},
        {"url": "https://example.com", "expires_in": 10**12},
    ]
    for body in cases:
        resp, _ = c.call("POST", "/api/v1/links", body)
        assert resp.status == 400, body
    assert c.call("PATCH", "/api/v1/links/abc", {})[0].status in (400, 404)
    assert c.call("GET", "/api/v1/links/../../etc/passwd")[0].status in (400, 404)
    assert c.call("GET", "/api/v1/links?q=" + "%27%3B%20DROP%20TABLE%20users%3B--")[0].status == 200
    assert c.call("GET", "/api/v1/me")[0].status == 200


def test_search_is_literal_not_a_pattern(server):
    c = owner(server)
    c.call("POST", "/api/v1/links", {"url": "https://example.com/1", "title": "100% off"})
    c.call("POST", "/api/v1/links", {"url": "https://example.com/2", "title": "other"})
    _, hit = c.call("GET", "/api/v1/links?q=100%25")
    _, wild = c.call("GET", "/api/v1/links?q=%25")
    assert len(hit["links"]) == 1 and len(wild["links"]) == 1


# ---- the page ---------------------------------------------------------------------------------
def test_app_page_is_served_with_a_fresh_nonce_and_strict_csp(server):
    c = Client(server)
    seen = []
    for _ in range(2):
        resp, page = c.call("GET", "/app", auth=False)
        csp = resp.getheader("Content-Security-Policy")
        nonce = re.search(r"script-src 'nonce-([^']+)'", csp).group(1)
        seen.append(nonce)
        assert resp.status == 200 and "default-src 'none'" in csp and "'unsafe-inline'" not in csp
        assert page.decode().count(f'nonce="{nonce}"') == 2
        assert "frame-ancestors 'none'" in csp
    assert seen[0] != seen[1]


def test_page_has_no_inline_handlers_external_urls_or_innerhtml():
    html = render_app("N")
    assert not re.search(r"\son[a-z]+\s*=\s*[\"']", html.split("<script")[0])
    assert "innerHTML" not in html and "document.write" not in html and "eval(" not in html
    assert "<link" not in html and "@import" not in html
    assert not re.search(r"(src|href)\s*=\s*[\"']https?://", html)
    assert "fonts.googleapis" not in html
    assert not re.search(r'style\s*=\s*"', html.split("<script")[0])


def test_stored_script_title_is_returned_as_data_not_markup(server):
    c = owner(server)
    evil = "<script>alert(1)</script><img src=x onerror=alert(2)>"
    resp, link = c.call("POST", "/api/v1/links", {"url": "https://example.com/e", "title": evil})
    assert resp.status == 201
    resp, listing = c.call("GET", "/api/v1/links")
    assert resp.getheader("Content-Type").startswith("application/json")
    assert listing["links"][0]["title"] == evil
    assert resp.getheader("X-Content-Type-Options") == "nosniff"


def test_public_v2_api_still_works_beside_the_portal(server):
    c = Client(server)
    resp, link = c.call(
        "POST",
        "/api/links",
        {"url": "https://example.com/pub", "alias": "public-1", "title": "Public"},
        auth=False,
    )
    assert resp.status == 201 and link["code"] == "public-1"
    assert c.call("GET", "/public-1", auth=False)[0].status == 302
    assert c.call("GET", "/healthz", auth=False)[0].status == 200
    assert c.call("GET", "/api/aliases/free-name", auth=False)[0].status == 200
