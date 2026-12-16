"""Release agent, deploy gate, deploy and reporting stages (OR-17).

All deterministic: no model is called. The smoke test starts the built product on a free port,
exercises it, runs the load test and stops it. "Deploy" means writing run instructions; this
build never starts a service the user did not ask for.
"""

from __future__ import annotations

import http.client
import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..gates import GateTrigger, deploy_gate
from ..machine import Handler, RunContext, StageResult
from ..report import build_report, format_report
from ..schemas import Spec, TaskPlan
from .coder import workspace

P95_TARGET_MS = 50.0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(port: int, method: str, path: str, body: Any = None) -> tuple[int, bytes, str | None]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, json.dumps(body) if body is not None else None)
    r = conn.getresponse()
    data = r.read()
    loc = r.getheader("Location")
    conn.close()
    return r.status, data, loc


def smoke_test(ws: Path, load_requests: int = 200) -> dict[str, Any]:
    """Start the product, walk the main flow, run the load test, stop it."""
    steps: list[dict[str, Any]] = []
    port = _free_port()
    db = ws / ".smoke.db"
    proc = subprocess.Popen(
        [sys.executable, "-m", "app", "--port", str(port), "--db", str(db)],
        cwd=ws,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    def step(name: str, ok: bool, detail: str = "") -> bool:
        steps.append({"step": name, "ok": ok, "detail": detail})
        return ok

    load: dict[str, Any] | None = None
    try:
        up = False
        for _ in range(60):
            if proc.poll() is not None:
                break
            try:
                up = _call(port, "GET", "/healthz")[0] == 200
                if up:
                    break
            except OSError:
                time.sleep(0.25)
        if step("starts and answers /healthz", up) and up:
            status, data, _ = _call(port, "POST", "/api/links", {"url": "https://example.com/s"})
            code = json.loads(data).get("code", "") if status == 201 else ""
            if step("creates a link (201, 7-char code)", status == 201 and len(code) == 7):
                status, _, loc = _call(port, "GET", f"/{code}")
                step("redirects (302 to the destination)", status == 302 and bool(loc), str(loc))
                status, data, _ = _call(port, "GET", f"/api/links/{code}/stats")
                step(
                    "stats counts the click",
                    status == 200 and json.loads(data)["total_clicks"] == 1,
                )
            status, data, _ = _call(port, "GET", "/api/metrics")
            m = json.loads(data) if status == 200 else {}
            step(
                "metrics has p50/p90/p99/p100",
                set(m.get("latency_ms", {})) >= {"p50", "p90", "p99", "p100"},
            )
            if (ws / "loadtest.py").exists():
                p = subprocess.run(
                    [
                        sys.executable,
                        "loadtest.py",
                        "--url",
                        f"http://127.0.0.1:{port}",
                        "--requests",
                        str(load_requests),
                        "--concurrency",
                        "8",
                    ],
                    cwd=ws,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                try:
                    load = json.loads(p.stdout)
                except ValueError:
                    load = None
                step(
                    "load test has zero errors",
                    p.returncode == 0 and bool(load and load["errors"] == 0),
                )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        for f in ws.glob(".smoke.db*"):
            f.unlink(missing_ok=True)
    p95 = load["p95_ms"] if load else None
    return {
        "passed": all(s["ok"] for s in steps) and bool(steps),
        "steps": steps,
        "load": load,
        "p95_target_ms": P95_TARGET_MS,
        "p95_target_met": bool(p95 is not None and p95 <= P95_TARGET_MS),
        "machine_note": "measured on this machine only; not a Tier C result",
    }


def docker_build(ws: Path, tag: str) -> dict[str, Any]:
    if not shutil.which("docker"):
        return {"status": "skipped", "detail": "docker is not installed"}
    p = subprocess.run(
        ["docker", "build", "-t", tag, "."], cwd=ws, capture_output=True, text=True, timeout=900
    )
    return {
        "status": "passed" if p.returncode == 0 else "failed",
        "detail": (p.stdout + p.stderr)[-500:],
    }


def make_release_handler(provider_name: str) -> Handler:
    def handler(ctx: RunContext) -> StageResult:
        ws = workspace(ctx)
        smoke = smoke_test(ws)
        docker: dict[str, Any] = (
            docker_build(ws, f"agentflow-{ctx.state.run_id}")
            if ctx.config.release_docker
            else {"status": "skipped", "detail": "release_docker is off in the config"}
        )
        evidence = {"provider": provider_name, "smoke": smoke, "docker": docker}
        (ctx.store.dir / "release.json").write_text(
            json.dumps(evidence, indent=2), encoding="utf-8"
        )
        ctx.audit.log("release_smoke", passed=smoke["passed"], docker=docker["status"])
        gate = None
        if not smoke["passed"]:
            bad = [s["step"] for s in smoke["steps"] if not s["ok"]] or ["did not start"]
            gate = GateTrigger(
                "retries_exhausted",
                f"release smoke test failed: {', '.join(bad)}",
                [str(ctx.store.dir / "release.json")],
            )
        return StageResult("deploy_gate", gate=gate)

    return handler


def deploy_gate_handler(ctx: RunContext) -> StageResult:
    return StageResult("deploying", gate=deploy_gate("local (instructions only)"))


def deploying_handler(ctx: RunContext) -> StageResult:
    ws = workspace(ctx)
    text = (
        "# Run the generated product\n\n"
        f"    cd {ws}\n"
        "    python -m app --port 8000\n"
        "    python -m pytest -q\n"
        "    python loadtest.py --url http://127.0.0.1:8000\n\n"
        "Then open http://127.0.0.1:8000. With Docker: `docker compose up` in that folder.\n"
    )
    (ctx.store.dir / "DEPLOY.md").write_text(text, encoding="utf-8")
    ctx.audit.log("deployed", target="local instructions", path=str(ws))
    return StageResult("reporting")


def make_reporting_handler(provider_name: str) -> Handler:
    def handler(ctx: RunContext) -> StageResult:
        spec = ctx.store.read_model("spec.json", Spec)
        plan = ctx.store.read_model("tasks.json", TaskPlan)
        rel: dict[str, Any] = {}
        if (ctx.store.dir / "release.json").exists():
            rel = json.loads((ctx.store.dir / "release.json").read_text(encoding="utf-8"))
        lines = [f"# Engineering summary: run {ctx.state.run_id}", ""]
        if provider_name == "offline":
            lines += [
                "> **Offline provider.** The code below is a bundled reference, "
                "not model-generated. This run tests the harness, not a model.",
                "",
            ]
        lines += [f"Provider: {provider_name}", f"Spec v{spec.version}: {spec.summary}", ""]
        lines.append("## Tasks")
        lines += [
            f"- {t.id} {t.title}: {t.status} (satisfies {', '.join(t.satisfies)})"
            for t in plan.tasks
        ]
        smoke = rel.get("smoke")
        if smoke:
            lines += [
                "",
                "## Release evidence",
                f"- smoke test: {'passed' if smoke['passed'] else 'FAILED'}",
            ]
            lines += [f"  - {'ok' if s['ok'] else 'FAIL'}: {s['step']}" for s in smoke["steps"]]
            if smoke.get("load"):
                ld = smoke["load"]
                lines.append(
                    f"- local load test: {ld['requests']} requests, {ld['errors']} errors, "
                    f"p50 {ld['p50_ms']:.2f} / p90 {ld['p90_ms']:.2f} / p99 {ld['p99_ms']:.2f} / "
                    f"p100 {ld['p100_ms']:.2f} ms; p95 target {smoke['p95_target_ms']} ms "
                    f"{'met' if smoke['p95_target_met'] else 'NOT met'} ({smoke['machine_note']})"
                )
            lines.append(
                f"- docker build: {rel['docker']['status']} ({rel['docker']['detail'][:80]})"
            )
        lines += [
            "",
            "## Not verified",
            "- coverage is not measured",
            "- Tier C scale (replicas, Redis, Postgres) is not exercised",
            "",
            "## Run report",
            "```",
            format_report(build_report(ctx.audit.read())).replace(
                "status: running", "status: completing (written by the reporting stage)", 1
            ),
            "```",
            "",
        ]
        (ctx.store.dir / "SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")
        return StageResult("completed")

    return handler
