import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from agentflow.runstore import RunStore
from agentflow.web import OperatorApp, serve
from tests.test_web import make_run


@pytest.fixture
def web(tmp_path):
    resumed: list[str] = []
    app = OperatorApp(tmp_path, resumed.append, token="tok")
    server = serve(app, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{server.server_address[1]}", tmp_path, resumed
    server.shutdown()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def post(url, data, headers=None):
    req = urllib.request.Request(
        url, urllib.parse.urlencode(data).encode(), headers=headers or {}, method="POST"
    )
    try:
        r = urllib.request.build_opener(NoRedirect).open(req)
        return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_approve_over_http_records_a_web_decision(web):
    _, base, runs, _ = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    assert (
        post(
            f"{base}/approvals/{rid}/decide",
            {"token": "tok", "decision": "approve", "comment": "ok"},
        )
        == 303
    )
    dec = svc.get_decision(rid)
    assert dec and dec.decision == "approve" and dec.decided_by == "web" and dec.comment == "ok"


@pytest.mark.parametrize("decision", ["reject", "edit", "abort"])
def test_other_decisions(web, decision):
    _, base, runs, _ = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    assert post(f"{base}/approvals/{rid}/decide", {"token": "tok", "decision": decision}) == 303
    assert svc.get_decision(rid).decision == decision


def test_missing_or_wrong_token_is_refused_and_nothing_changes(web):
    _, base, runs, _ = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    assert post(f"{base}/approvals/{rid}/decide", {"decision": "approve"}) == 403
    assert post(f"{base}/approvals/{rid}/decide", {"token": "x", "decision": "approve"}) == 403
    assert svc.get_decision(rid) is None


def test_first_decision_wins(web):
    _, base, runs, _ = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    assert post(f"{base}/approvals/{rid}/decide", {"token": "tok", "decision": "reject"}) == 303
    assert post(f"{base}/approvals/{rid}/decide", {"token": "tok", "decision": "approve"}) == 409
    assert svc.get_decision(rid).decision == "reject"


def test_invalid_decision_unknown_approval_and_foreign_origin(web):
    _, base, runs, _ = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    assert post(f"{base}/approvals/{rid}/decide", {"token": "tok", "decision": "nuke"}) == 400
    assert post(f"{base}/approvals/nope/decide", {"token": "tok", "decision": "approve"}) == 404
    assert (
        post(
            f"{base}/approvals/{rid}/decide",
            {"token": "tok", "decision": "approve"},
            {"Origin": "http://evil.example"},
        )
        == 403
    )
    assert svc.get_decision(rid) is None


def test_oversized_form_is_refused(web):
    _, base, runs, _ = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    assert (
        post(
            f"{base}/approvals/{rid}/decide",
            {"token": "tok", "decision": "approve", "comment": "x" * 30000},
        )
        == 413
    )


def test_resume_runs_in_the_background_and_needs_the_token(web):
    app, base, runs, resumed = web
    svc = make_run(runs, "r1")
    rid = svc.pending()[0].id
    post(f"{base}/approvals/{rid}/decide", {"token": "tok", "decision": "approve"})
    assert post(f"{base}/run/r1/resume", {}) == 403
    assert post(f"{base}/run/r1/resume", {"token": "tok"}) == 303
    for _ in range(50):
        if resumed:
            break
        time.sleep(0.05)
    assert resumed == ["r1"]
    assert post(f"{base}/run/nope/resume", {"token": "tok"}) == 404
    assert RunStore(runs, "r1").exists()


def test_a_failing_resume_is_shown_not_fatal(tmp_path):
    def boom(_: str) -> None:
        raise RuntimeError("provider down")

    app = OperatorApp(tmp_path, boom, token="t")
    make_run(tmp_path, "r1")
    app.start_resume("r1")
    for _ in range(50):
        if app.resuming["r1"].startswith("failed"):
            break
        time.sleep(0.05)
    assert "provider down" in app.run_page("r1")
