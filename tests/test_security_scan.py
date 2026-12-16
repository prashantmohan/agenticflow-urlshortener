"""T21 / OR-22: the Tester's security scan and the product's hostile-input suite."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from agentflow.agents.tester import run_checks, security_scan
from tests.test_release import materialize


def write(ws: Path, name: str, text: str) -> None:
    (ws / name).parent.mkdir(parents=True, exist_ok=True)
    (ws / name).write_text(text)


@pytest.mark.parametrize(
    "code,expected",
    [
        ('db.execute(f"SELECT * FROM t WHERE a={user}")', "SQL built by string formatting"),
        ('db.execute("SELECT * FROM t WHERE a=" + user)', "SQL built by string formatting"),
        ('db.execute("SELECT * FROM t WHERE a=%s" % user)', "SQL built by string formatting"),
        ('db.execute("SELECT {}".format(user))', "SQL built by string formatting"),
        ('cur.executescript(f"DROP TABLE {name}")', "SQL built by string formatting"),
        ("subprocess.run(cmd, shell=True)", "shell=True"),
        ("eval(text)", "use of eval()"),
        ("exec(text)", "use of exec()"),
        ("os.system(cmd)", "os.system()"),
        ("pickle.loads(blob)", "unsafe deserialization"),
        ("yaml.load(text)", "yaml.load without a safe Loader"),
        ('KEY = "AIza' + "x" * 35 + '"', "key-shaped literal"),
        ('K = "sk-ant-' + "a" * 30 + '"', "key-shaped literal"),
    ],
)
def test_each_risky_pattern_is_found(tmp_path, code, expected):
    write(
        tmp_path,
        "app/x.py",
        f"import os\n\ndef f(db, cur, user, cmd, text, blob, name):\n    {code}\n",
    )
    findings = security_scan(tmp_path)
    assert findings and expected in findings[0] and findings[0].startswith("app/x.py:")


@pytest.mark.parametrize(
    "code",
    [
        'db.execute("SELECT * FROM t WHERE a=?", (user,))',
        'db.execute(f"SELECT {COLUMNS} FROM t WHERE a=?", (user,))',  # constant interpolation
        'db.execute("SELECT 1 " "FROM t")',
        "subprocess.run(cmd, shell=False)",
        "yaml.load(text, Loader=SafeLoader)",
        "yaml.safe_load(text)",
        "json.loads(text)",
    ],
)
def test_safe_patterns_are_not_flagged(tmp_path, code):
    write(tmp_path, "app/x.py", f"COLUMNS = 'a'\n\ndef f(db, cmd, user, text):\n    {code}\n")
    assert security_scan(tmp_path) == []


def test_tests_are_not_scanned(tmp_path):
    write(tmp_path, "tests/test_x.py", "def test_a():\n    eval('1')\n")
    assert security_scan(tmp_path) == []


def test_a_syntax_error_is_left_to_the_test_run(tmp_path):
    write(tmp_path, "app/x.py", "def (:\n")
    assert security_scan(tmp_path) == []


def test_a_finding_fails_the_verdict_even_when_every_test_passes(tmp_path):
    write(tmp_path, "tests/test_ok.py", "def test_ok():\n    assert True\n")
    write(tmp_path, "app/x.py", "def f(db, u):\n    db.execute('SELECT ' + u)\n")
    results = {r.name: r for r in run_checks(tmp_path, 60)}
    assert results["pytest"].status == "passed"
    assert results["security-scan"].status == "failed"
    assert "app/x.py:2" in results["security-scan"].output_tail


def test_the_bundled_greenfield_product_passes_the_scan_and_its_security_suite(tmp_path):
    ws = materialize(tmp_path)
    assert security_scan(ws) == []
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_security.py", "tests/test_validate.py"],
        cwd=ws, capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    assert out.returncode == 0, out.stdout[-1500:]
