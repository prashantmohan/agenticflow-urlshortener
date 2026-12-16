"""Operator web page (OR-105, OR-106).

A small local page over the same run folders and the same ApprovalService the CLI uses.
Standard library only. Binds to 127.0.0.1 by default. Every value shown is HTML-escaped.
State-changing requests need the per-process token and a local Host header. The first
decision on an approval wins, exactly as on the command line.
"""

from __future__ import annotations

import html
import json
import re
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .approvals import AlreadyDecided, ApprovalService, InvalidDecision, UnknownApproval
from .runstore import list_runs

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
MAX_FORM = 16_384
CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'"
STYLE = (
    "body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}"
    "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:.3rem;"
    "text-align:left;vertical-align:top}pre{background:#f5f5f5;padding:.6rem;overflow:auto}"
    ".box{border:1px solid #c90;background:#fff8e6;padding:.8rem;margin:1rem 0}"
    ".bad{color:#b00020}.ok{color:#0a6b2b}"
)

Resume = Callable[[str], None]


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _read(path: Path, limit: int = 60_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


class OperatorApp:
    def __init__(self, runs_dir: Path | str, resume: Resume, token: str | None = None):
        self.runs_dir = Path(runs_dir)
        self.resume_fn = resume
        self.token = token or secrets.token_urlsafe(24)
        self.resuming: dict[str, str] = {}  # run id -> "running" or an error message
        self.lock = threading.Lock()

    # ---- helpers -------------------------------------------------------------------
    def run_dir(self, run_id: str) -> Path | None:
        if not SAFE_ID.match(run_id):
            return None
        path = self.runs_dir / run_id
        return path if (path / "state.json").exists() else None

    def find_request(self, approval_id: str) -> ApprovalService | None:
        if not SAFE_ID.match(approval_id):
            return None
        for rid in list_runs(self.runs_dir):
            svc = ApprovalService(self.runs_dir / rid)
            if svc._req_path(approval_id).exists():
                return svc
        return None

    def page(self, title: str, body: str) -> str:
        return (
            f"<!doctype html><meta charset=utf-8><title>{esc(title)}</title>"
            f"<style>{STYLE}</style><p><a href='/'>agentflow</a> operator page "
            f"(local, offline runs are canned output)</p><h1>{esc(title)}</h1>{body}"
        )

    def approval_form(self, req_id: str, options: list[str]) -> str:
        buttons = "".join(
            f"<button name=decision value='{esc(o)}'>{esc(o)}</button> " for o in options
        )
        return (
            f"<form method=post action='/approvals/{esc(req_id)}/decide'>"
            f"<input type=hidden name=token value='{esc(self.token)}'>"
            "<p><input name=comment maxlength=500 size=60 placeholder='comment (optional)'></p>"
            f"<p>{buttons}</p></form>"
        )

    # ---- pages -----------------------------------------------------------------------
    def index(self) -> str:
        rows, pending = [], []
        for rid in list_runs(self.runs_dir):
            rdir = self.runs_dir / rid
            try:
                st = json.loads(_read(rdir / "state.json"))
            except ValueError:
                continue
            rows.append(
                f"<tr><td><a href='/run/{esc(rid)}'>{esc(rid)}</a></td>"
                f"<td>{esc(st.get('scenario'))}</td><td>{esc(st.get('status'))}</td><td>{esc(st.get('stage'))}</td></tr>"
            )
            for req in ApprovalService(rdir).pending():
                pending.append(
                    f"<tr><td>{esc(req.id)}</td><td>{esc(req.reason)}</td>"
                    f"<td>{esc(req.summary)}</td><td><a href='/run/{esc(rid)}'>open</a></td></tr>"
                )
        body = "<h2>Pending approvals</h2>"
        body += (
            "<table><tr><th>id<th>reason<th>summary<th></tr>" + "".join(pending) + "</table>"
            if pending
            else "<p>nothing pending</p>"
        )
        body += "<h2>Runs</h2>"
        body += (
            "<table><tr><th>run<th>scenario<th>status<th>stage</tr>" + "".join(rows) + "</table>"
            if rows
            else "<p>no runs yet</p>"
        )
        return self.page("Runs", body)

    def run_page(self, run_id: str) -> str | None:
        d = self.run_dir(run_id)
        if d is None:
            return None
        st: dict[str, Any] = json.loads(_read(d / "state.json"))
        body = (
            f"<p>scenario <b>{esc(st.get('scenario'))}</b>, status <b>{esc(st.get('status'))}</b>"
            f", stage <b>{esc(st.get('stage'))}</b></p>"
        )
        if st.get("failure_reason"):
            body += f"<p class=bad>reason: {esc(st['failure_reason'])}</p>"
        state = self.resuming.get(run_id)
        if state:
            body += f"<p>resume: {esc(state)}</p>"
        svc = ApprovalService(d)
        for req in svc.pending():
            body += (
                f"<div class=box><b>Approval needed</b> [{esc(req.reason)}] at {esc(req.stage)}"
                f"<p>{esc(req.summary)}</p>"
            )
            for p in req.artifact_paths:
                if p.endswith(".json") and "pending_" in p:
                    body += f"<pre>{esc(_read(Path(p), 6000))}</pre>"
            body += self.approval_form(req.id, list(req.options)) + "</div>"
        decided = sorted((d / "approvals").glob("*.decision.json"))
        if decided:
            body += "<h2>Decisions</h2><table><tr><th>id<th>decision<th>by<th>comment</tr>"
            for dpath in decided:
                dec = json.loads(_read(dpath))
                body += (
                    f"<tr><td>{esc(dec.get('request_id'))}</td><td>{esc(dec.get('decision'))}</td>"
                    f"<td>{esc(dec.get('decided_by'))}</td><td>{esc(dec.get('comment'))}</td></tr>"
                )
            body += "</table>"
        if st.get("status") == "paused" and not svc.pending() and st.get("pending_approval_id"):
            body += (
                f"<form method=post action='/run/{esc(run_id)}/resume'>"
                f"<input type=hidden name=token value='{esc(self.token)}'>"
                "<button>Resume run</button></form>"
            )
        spec = _read(d / "spec.json")
        if spec:
            try:
                sj = json.loads(spec)
                body += f"<h2>Specification</h2><p>{esc(sj.get('summary', ''))}</p><ul>"
                for r in sj.get("requirements", []):
                    body += f"<li><b>{esc(r.get('id'))}</b> {esc(r.get('text'))}</li>"
                body += "</ul>"
            except ValueError:
                pass
        diffs = sorted((d / "diffs").glob("*.diff")) if (d / "diffs").exists() else []
        if diffs:
            body += (
                "<h2>Diffs</h2><p>"
                + " ".join(
                    f"<a href='/run/{esc(run_id)}/diff/{esc(p.stem)}'>{esc(p.stem)}</a>"
                    for p in diffs
                )
                + "</p>"
            )
        summary = _read(d / "SUMMARY.md")
        if summary:
            body += f"<h2>Engineering summary</h2><pre>{esc(summary)}</pre>"
        return self.page(f"Run {run_id}", body)

    def diff_page(self, run_id: str, task: str) -> str | None:
        d = self.run_dir(run_id)
        if d is None or not SAFE_ID.match(task):
            return None
        path = d / "diffs" / f"{task}.diff"
        if not path.exists():
            return None
        return self.page(f"Diff {task}", f"<pre>{esc(_read(path))}</pre>")

    # ---- actions ---------------------------------------------------------------------
    def decide(self, approval_id: str, form: dict[str, str]) -> tuple[int, str]:
        svc = self.find_request(approval_id)
        if svc is None:
            return 404, "unknown approval"
        try:
            svc.decide(
                approval_id,
                form.get("decision", ""),  # type: ignore[arg-type]
                comment=form.get("comment", "")[:500],
                decided_by="web",
            )
        except AlreadyDecided:
            return 409, "already decided; the first decision wins"
        except (InvalidDecision, UnknownApproval) as exc:
            return 400, str(exc)
        return 200, svc.run_id

    def start_resume(self, run_id: str) -> tuple[int, str]:
        if self.run_dir(run_id) is None:
            return 404, "unknown run"
        with self.lock:
            if self.resuming.get(run_id) == "running":
                return 409, "already resuming"
            self.resuming[run_id] = "running"

        def work() -> None:
            try:
                self.resume_fn(run_id)
                self.resuming[run_id] = "finished"
            except Exception as exc:  # shown on the page; never crashes the server
                self.resuming[run_id] = f"failed: {exc}"

        threading.Thread(target=work, daemon=True).start()
        return 202, "resuming"


def make_handler(app: OperatorApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = 15
        server_version = "agentflow-web"

        def log_message(self, *a: object) -> None:
            pass

        def _local_host(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost", "::1")

        def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8") -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, where: str) -> None:
            self.send_response(303)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            if not self._local_host():
                return self._send(403, "forbidden host", "text/plain")
            path = urlparse(self.path).path
            parts = [p for p in path.split("/") if p]
            page: str | None = None
            if not parts:
                page = app.index()
            elif parts[0] == "run" and len(parts) == 2:
                page = app.run_page(parts[1])
            elif parts[0] == "run" and len(parts) == 4 and parts[2] == "diff":
                page = app.diff_page(parts[1], parts[3])
            if page is None:
                return self._send(404, app.page("Not found", "<p>nothing here</p>"))
            self._send(200, page)

        def do_POST(self) -> None:
            if not self._local_host():
                return self._send(403, "forbidden host", "text/plain")
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost", "::1"):
                return self._send(403, "forbidden origin", "text/plain")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._send(400, "bad length", "text/plain")
            if length < 0 or length > MAX_FORM:
                self.close_connection = True
                return self._send(413, "too large", "text/plain")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            form = {k: v[0] for k, v in parse_qs(raw, max_num_fields=20).items()}
            if not secrets.compare_digest(form.get("token", ""), app.token):
                return self._send(403, "missing or wrong token", "text/plain")
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            if len(parts) == 3 and parts[0] == "approvals" and parts[2] == "decide":
                code, msg = app.decide(parts[1], form)
                if code == 200:
                    return self._redirect(f"/run/{msg}")
                return self._send(code, msg, "text/plain")
            if len(parts) == 3 and parts[0] == "run" and parts[2] == "resume":
                code, msg = app.start_resume(parts[1])
                if code in (200, 202):
                    return self._redirect(f"/run/{parts[1]}")
                return self._send(code, msg, "text/plain")
            self._send(404, "not found", "text/plain")

    return Handler


def serve(app: OperatorApp, host: str = "127.0.0.1", port: int = 8700) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.daemon_threads = True
    return server
