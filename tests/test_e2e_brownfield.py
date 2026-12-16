"""T112 / M1 exit test: greenfield, then a brownfield run seeded from its workspace, with the
migration gate decided over the web page's HTTP interface."""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from click.testing import CliRunner

from agentflow.cli import main
from agentflow.web import OperatorApp, serve

pytestmark = pytest.mark.slow
ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for name in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "AGENTFLOW_PROVIDER"):
        monkeypatch.delenv(name, raising=False)


def cli(*args: str):
    return CliRunner().invoke(main, list(args))


def test_brownfield_from_a_greenfield_workspace_through_the_web_gate(tmp_path):
    runs = tmp_path / "runs"
    base = ["--runs-dir", str(runs), "--provider", "offline"]
    # 1. greenfield completes
    res = cli("run", str(ROOT / "scenarios/greenfield.md"), "--no-prompt", "--run-id", "g1", *base)
    assert "deploy_gate" in res.output, res.output
    assert (
        cli("approve", "g1-apr-0001", "--runs-dir", str(runs), "--decision", "approve").exit_code
        == 0
    )
    assert "completed" in cli("resume", "g1", *base).output
    # 2. brownfield seeded from it reaches the migration gate
    res = cli(
        "run",
        str(ROOT / "scenarios/brownfield.md"),
        "--scenario",
        "brownfield",
        "--no-prompt",
        "--run-id",
        "b1",
        "--baseline",
        str(runs / "g1" / "workspace"),
        *base,
    )
    assert "paused (stage: executing)" in res.output, res.output
    pending = cli("approvals", "--runs-dir", str(runs)).output
    assert "migration files: migrations/001_add_title.sql [additive]" in pending

    # 3. decide it over HTTP on the web page, then resume from the page
    app = OperatorApp(runs, lambda rid: cli("resume", rid, *base), token="tok")
    server = serve(app, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        page = urllib.request.urlopen(f"{url}/run/b1").read().decode()
        assert "migrations/001_add_title.sql" in page and "additive" in page

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None

        def post(path: str, data: dict[str, str]) -> None:
            req = urllib.request.Request(url + path, urllib.parse.urlencode(data).encode())
            try:
                urllib.request.build_opener(NoRedirect).open(req)
            except urllib.error.HTTPError as e:
                assert e.code == 303

        post(
            "/approvals/b1-apr-0001/decide",
            {"token": "tok", "decision": "approve", "comment": "additive only"},
        )
        post("/run/b1/resume", {"token": "tok"})
        for _ in range(900):
            if app.resuming.get("b1") in ("finished",) or str(app.resuming.get("b1")).startswith(
                "failed"
            ):
                break
            time.sleep(0.5)
        assert app.resuming["b1"] == "finished"
    finally:
        server.shutdown()

    state = json.loads((runs / "b1" / "state.json").read_text())
    assert state["status"] == "paused" and state["stage"] == "deploy_gate"
    # 4. the baseline's own tests passed against the changed product, and are untouched
    checks = {c["name"]: c for c in json.loads((runs / "b1" / "tester.json").read_text())["checks"]}
    assert checks["regression"]["status"] == "passed", checks["regression"]
    assert checks["pytest"]["status"] == "passed"
    for p in (runs / "b1" / "baseline" / "tests").glob("test_*.py"):
        assert (runs / "b1" / "workspace" / "tests" / p.name).read_bytes() == p.read_bytes()
    assert (runs / "b1" / "workspace" / "migrations" / "001_add_title.sql").exists()
    audit = (runs / "b1" / "audit.jsonl").read_text()
    assert '"decided_by": "web"' in audit or '"decided_by":"web"' in audit
