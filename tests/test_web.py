import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from agentflow.approvals import ApprovalService
from agentflow.runstore import RunStore
from agentflow.web import OperatorApp, serve


def make_run(runs: Path, rid: str, summary: str = "plain") -> ApprovalService:
    store = RunStore(runs, rid)
    state = store.create("brownfield", "req")
    state.status, state.stage = "paused", "executing"
    svc = ApprovalService(store.dir)
    req = svc.create(stage="executing", reason="risky_change", summary=summary)
    state.pending_approval_id = req.id
    store.save(state)
    return svc


@pytest.fixture
def web(tmp_path):
    resumed: list[str] = []
    app = OperatorApp(tmp_path, resumed.append, token="tok")
    server = serve(app, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{server.server_address[1]}", tmp_path, resumed
    server.shutdown()


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def test_binds_to_loopback(web):
    app, base, *_ = web
    assert base.startswith("http://127.0.0.1:")


def test_index_lists_runs_and_pending_approvals(web):
    _, base, runs, _ = web
    make_run(runs, "r1", "migration 001")
    code, body, headers = get(base + "/")
    assert code == 200 and "r1" in body and "migration 001" in body and "risky_change" in body
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in headers["Content-Security-Policy"]


def test_empty_state(web):
    _, base, *_ = web
    assert "nothing pending" in get(base + "/")[1] and "no runs yet" in get(base + "/")[1]


def test_values_are_html_escaped(web):
    _, base, runs, _ = web
    make_run(runs, "r1", "<script>alert(1)</script>")
    body = get(base + "/run/r1")[1]
    assert "<script>alert(1)" not in body and "&lt;script&gt;" in body
    assert "<script>" not in get(base + "/")[1]


def test_run_page_shows_spec_and_diff(web):
    _, base, runs, _ = web
    make_run(runs, "r1")
    (runs / "r1" / "spec.json").write_text(
        json.dumps({"summary": "S <b>", "requirements": [{"id": "FR-1", "text": "T"}]})
    )
    (runs / "r1" / "diffs").mkdir()
    (runs / "r1" / "diffs" / "B1.diff").write_text("+<x>\n")
    body = get(base + "/run/r1")[1]
    assert "FR-1" in body and "S &lt;b&gt;" in body and "/run/r1/diff/B1" in body
    assert "+&lt;x&gt;" in get(base + "/run/r1/diff/B1")[1]


@pytest.mark.parametrize(
    "path", ["/run/..", "/run/%2e%2e", "/run/a%2fb", "/run/nope", "/run/r1/diff/..%2f..", "/zzz"]
)
def test_bad_paths_are_404(web, path):
    _, base, runs, _ = web
    make_run(runs, "r1")
    assert get(base + path)[0] == 404


def test_foreign_host_header_is_refused(web):
    _, base, *_ = web
    req = urllib.request.Request(base + "/", headers={"Host": "evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403
