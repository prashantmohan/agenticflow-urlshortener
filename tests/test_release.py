"""T16 / OR-17: smoke test, deploy gate, deploy instructions and the engineering summary."""

from __future__ import annotations

import json
from pathlib import Path

from agentflow.agents.release import smoke_test
from agentflow.config import Config
from agentflow.gates import is_auto_approvable
from agentflow.llm.base import LLMRequest
from agentflow.offline import OfflineProvider


def materialize(dest: Path) -> Path:
    prov = OfflineProvider()
    for tid in prov.tasks:
        req = LLMRequest(
            stage="coder", model="m", system="s", prompt=f"TASK_ID: {tid}\n", max_output_tokens=1
        )
        for f in json.loads(prov.complete(req).text)["files"]:
            path = dest / f["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f["content"], encoding="utf-8")
    return dest


def test_smoke_test_passes_on_the_reference_product(tmp_path):
    result = smoke_test(materialize(tmp_path), load_requests=40)
    assert result["passed"], result["steps"]
    assert result["load"]["errors"] == 0
    assert "not a Tier C result" in result["machine_note"]
    assert not list(tmp_path.glob(".smoke.db*"))  # cleaned up


def test_smoke_test_fails_loudly_when_the_product_does_not_start(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "__init__.py").write_text("")
    result = smoke_test(tmp_path, load_requests=10)
    assert result["passed"] is False
    assert result["steps"][0]["step"].startswith("starts") and not result["steps"][0]["ok"]


def test_smoke_test_detects_a_broken_redirect(tmp_path):
    materialize(tmp_path)
    server = tmp_path / "app" / "server.py"
    server.write_text(server.read_text().replace("self._send(302,", "self._send(200,"))
    result = smoke_test(tmp_path, load_requests=10)
    assert result["passed"] is False
    assert any(not s["ok"] and "redirect" in s["step"] for s in result["steps"])


def test_deploy_can_never_be_auto_approved():
    cfg = Config(auto_approve=["deploy"])  # type: ignore[list-item]
    assert is_auto_approvable("deploy", cfg) is False
