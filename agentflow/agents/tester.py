"""Tester agent (OR-16): runs the product's own checks and turns the output into a verdict.

No model is involved. The verdict comes from exit codes and parsed counts, so a model's
opinion of its own code never decides whether it passes.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .. import brownfield
from ..gates import evaluate_retries
from ..machine import Handler, RunContext, StageResult
from ..schemas import TaskPlan
from ..scope import match_glob
from .coder import workspace

TAIL = 3000


@dataclass
class CheckResult:
    name: str
    status: str  # passed | failed | skipped
    detail: str = ""
    output_tail: str = ""


def _run(cmd: list[str], cwd: Path, timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"
    return p.returncode, (p.stdout + p.stderr)


def parse_pytest(output: str) -> dict[str, Any]:
    """Counts and failing test files from pytest's summary and its FAILED/ERROR lines."""
    counts = {k: 0 for k in ("passed", "failed", "error", "errors")}
    for n, word in re.findall(r"(\d+) (passed|failed|errors?)\b", output):
        counts[word] = int(n)
    failing = sorted(
        {m.group(1) for m in re.finditer(r"^(?:FAILED|ERROR) ([\w./-]+\.py)", output, re.M)}
    )
    return {
        "passed": counts["passed"],
        "failed": counts["failed"],
        "errors": counts["error"] + counts["errors"],
        "failing_files": failing,
    }


_KEY_SHAPED = re.compile(
    r"AIza[0-9A-Za-z_\-]{30,}|sk-ant-[0-9A-Za-z_\-]{20,}|AKIA[0-9A-Z]{16}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
_SQL_METHODS = {"execute", "executemany", "executescript"}


def _constant_like(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) or (isinstance(node, ast.Name) and node.id.isupper())


def _sql_is_built(arg: ast.expr) -> bool:
    """True when the SQL text is assembled from something that is not a literal or CONSTANT."""
    if isinstance(arg, ast.JoinedStr):
        return any(
            isinstance(v, ast.FormattedValue) and not _constant_like(v.value) for v in arg.values
        )
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Add, ast.Mod)):
        return not (_constant_like(arg.left) and _constant_like(arg.right)) or isinstance(
            arg.op, ast.Mod
        )
    return (
        isinstance(arg, ast.Call)
        and isinstance(arg.func, ast.Attribute)
        and arg.func.attr == "format"
    )


def security_scan(ws: Path) -> list[str]:
    """Deterministic static checks on generated code. Returns `file:line: message` findings.

    It is a tripwire for the classic mistakes, not a proof of safety. Tests are not scanned.
    """
    findings: list[str] = []
    for path in sorted(ws.rglob("*.py")):
        rel = path.relative_to(ws).as_posix()
        if rel.startswith("tests/") or "/tests/" in rel or ".venv" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            if _KEY_SHAPED.search(line):
                findings.append(f"{rel}:{i}: key-shaped literal in source")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue  # the test run reports syntax errors
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in _SQL_METHODS and node.args and _sql_is_built(node.args[0]):
                findings.append(f"{rel}:{node.lineno}: SQL built by string formatting")
            if name in ("eval", "exec"):
                findings.append(f"{rel}:{node.lineno}: use of {name}()")
            if name in ("system", "popen") and isinstance(fn, ast.Attribute):
                findings.append(f"{rel}:{node.lineno}: shell command via os.{name}()")
            if name in ("loads", "load") and isinstance(fn, ast.Attribute):
                if isinstance(fn.value, ast.Name) and fn.value.id in ("pickle", "marshal"):
                    findings.append(f"{rel}:{node.lineno}: unsafe deserialization ({fn.value.id})")
            if name == "load" and isinstance(fn, ast.Attribute):
                if isinstance(fn.value, ast.Name) and fn.value.id == "yaml":
                    if not any(k.arg == "Loader" for k in node.keywords):
                        findings.append(f"{rel}:{node.lineno}: yaml.load without a safe Loader")
            for kw in node.keywords:
                if (
                    kw.arg == "shell"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value is True
                ):
                    findings.append(f"{rel}:{node.lineno}: subprocess with shell=True")
    return findings


def run_checks(ws: Path, timeout: int, run_dir: Path | None = None) -> list[CheckResult]:
    results: list[CheckResult] = []
    rc, out = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], ws, timeout)
    info = parse_pytest(out)
    ok = rc == 0 and info["passed"] > 0
    results.append(
        CheckResult(
            "pytest",
            "passed" if ok else "failed",
            f"{info['passed']} passed, {info['failed']} failed, {info['errors']} errors"
            + ("" if info["passed"] else " (no tests ran)"),
            out[-TAIL:],
        )
    )
    if shutil.which("ruff"):
        rc, out = _run(
            [
                "ruff",
                "check",
                "--isolated",  # ignore ambient config so the verdict is the same everywhere
                "--select",
                "E,F,I,B,UP",
                "--line-length",
                "100",
                ".",
            ],
            ws,
            timeout,
        )
        results.append(CheckResult("ruff", "passed" if rc == 0 else "failed", "", out[-TAIL:]))
    else:
        results.append(CheckResult("ruff", "skipped", "ruff is not installed"))
    if run_dir is not None and (run_dir / "baseline.json").exists():
        protected = brownfield.protected_violations(run_dir, ws)
        passed, out = brownfield.regression_run(run_dir, ws, timeout)
        info = parse_pytest(out)
        bad = bool(protected) or not passed
        results.append(
            CheckResult(
                "regression",
                "failed" if bad else "passed",
                (
                    f"baseline tests: {info['passed']} passed, {info['failed']} failed, "
                    f"{info['errors']} errors"
                    + (f"; {len(protected)} protected file(s) changed" if protected else "")
                ),
                ("\n".join(protected) + "\n" if protected else "") + out[-TAIL:],
            )
        )
    found = security_scan(ws)
    results.append(
        CheckResult(
            "security-scan",
            "failed" if found else "passed",
            f"{len(found)} finding(s)" if found else "no findings",
            "\n".join(found)[-TAIL:],
        )
    )
    results.append(CheckResult("coverage", "skipped", "coverage is not measured in this build"))
    return results


def make_tester_handler() -> Handler:
    def handler(ctx: RunContext) -> StageResult:
        plan = ctx.store.read_model("tasks.json", TaskPlan)
        results = run_checks(workspace(ctx), timeout=300, run_dir=ctx.store.dir)
        failed = [r for r in results if r.status == "failed"]
        verdict = "fail" if failed else "pass"
        ctx.store.dir.joinpath("tester.json").write_text(
            json.dumps({"verdict": verdict, "checks": [asdict(r) for r in results]}, indent=2),
            encoding="utf-8",
        )
        ctx.audit.log("tester_verdict", verdict=verdict, checks={r.name: r.status for r in results})
        if not failed:
            return StageResult("releasing")

        text = "\n\n".join(f"[{r.name}] {r.detail}\n{r.output_tail}" for r in failed)
        files = parse_pytest(text)["failing_files"] + re.findall(
            r"^([\w./-]+\.py):\d+: ", text, re.M
        )
        blamed = [
            t for t in plan.tasks if any(match_glob(f, g) for f in files for g in t.file_scope)
        ] or [plan.tasks[-1]]
        gate = None
        for task in blamed:
            task.status = "pending"
            task.attempts += 1
            ctx.state.data.setdefault("fix_feedback", {})[task.id] = text[-TAIL:]
            ctx.state.data.setdefault("last_error", {})[task.id] = failed[0].detail
            gate = gate or evaluate_retries(task, ctx.config, failed[0].detail)
        ctx.store.write_model("tasks.json", plan)
        if gate:
            for task in blamed:
                task.attempts = 0
            ctx.store.write_model("tasks.json", plan)
            return StageResult("executing", gate=gate)
        return StageResult("executing")

    return handler
