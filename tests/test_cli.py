import json

from click.testing import CliRunner

from agentflow.cli import main
from tests.helpers import plan_dict, spec_dict


def files(tmp_path, *, open_questions=False):
    req = tmp_path / "req.md"
    req.write_text("Build a URL shortener.")
    fixture = tmp_path / "fixture.json"
    fixture.write_text(
        json.dumps(
            {
                "requirements": (
                    [json.dumps(spec_dict(open_questions=True)), json.dumps(spec_dict())]
                    if open_questions
                    else [json.dumps(spec_dict())]
                ),
                "planner": [
                    json.dumps({**plan_dict(), "spec_version": 2 if open_questions else 1})
                ],
            }
        )
    )
    return req, fixture


def base_args(tmp_path, fixture):
    return [
        "--runs-dir",
        str(tmp_path / "runs"),
        "--config",
        str(tmp_path / "none.yaml"),  # absent on purpose: hermetic defaults
        "--provider",
        "fixture",
        "--fixture",
        str(fixture),
    ]


def invoke(args, **kw):
    return CliRunner().invoke(main, args, catch_exceptions=False, **kw)


def run_args(tmp_path, req, fixture, run_id="r1"):
    """`run` arguments that stop cleanly before the first stage with no handler."""
    return ["run", str(req), "--run-id", run_id, "--until", "executing",
            *base_args(tmp_path, fixture)]  # fmt: skip


def test_clean_run_reaches_the_until_stage(tmp_path):
    req, fixture = files(tmp_path)
    res = invoke(run_args(tmp_path, req, fixture))
    assert res.exit_code == 0
    assert "run r1: running (stage: executing)" in res.output
    assert (tmp_path / "runs" / "r1" / "tasks.json").exists()


def test_full_ambiguity_cycle_pause_list_approve_resume_report(tmp_path):
    req, fixture = files(tmp_path, open_questions=True)
    common = base_args(tmp_path, fixture)

    res = invoke(["run", str(req), "--run-id", "r1", "--until", "executing", *common])
    assert res.exit_code == 0 and "paused" in res.output
    assert "agentflow approve r1-apr-0001" in res.output

    res = invoke(["approvals", "--runs-dir", str(tmp_path / "runs")])
    assert "r1-apr-0001  [ambiguity]" in res.output

    res = invoke(
        [
            "approve",
            "r1-apr-0001",
            "--decision",
            "approve",
            "--comment",
            "Q-1: use 302",
            "--runs-dir",
            str(tmp_path / "runs"),
        ]
    )
    assert res.exit_code == 0 and "agentflow resume r1" in res.output
    assert "nothing pending" in invoke(["approvals", "--runs-dir", str(tmp_path / "runs")]).output

    res = invoke(["resume", "r1", "--until", "executing", *common])
    assert res.exit_code == 0 and "stage: executing" in res.output

    res = invoke(["report", "r1", "--runs-dir", str(tmp_path / "runs")])
    assert "p100" in res.output and "ambiguity" in res.output
    as_json = json.loads(
        invoke(["report", "r1", "--runs-dir", str(tmp_path / "runs"), "--json"]).output
    )
    assert as_json["gates"] == {"ambiguity": 1} and as_json["decisions"] == {"approve": 1}


def test_interactive_prompt_at_the_gate(tmp_path):
    req, fixture = files(tmp_path, open_questions=True)
    res = invoke(
        [
            "run",
            str(req),
            "--run-id",
            "r1",
            "--until",
            "executing",
            "--prompt",
            *base_args(tmp_path, fixture),
        ],
        input="approve\nQ-1: use 302\n",
    )
    assert res.exit_code == 0
    assert "approval needed [ambiguity]" in res.output
    assert "stage: executing" in res.output


def test_approving_twice_is_refused(tmp_path):
    req, fixture = files(tmp_path, open_questions=True)
    invoke(run_args(tmp_path, req, fixture))
    runs = ["--runs-dir", str(tmp_path / "runs")]
    assert invoke(["approve", "r1-apr-0001", "--decision", "approve", *runs]).exit_code == 0
    res = CliRunner().invoke(main, ["approve", "r1-apr-0001", "--decision", "reject", *runs])
    assert res.exit_code == 1 and "already has a decision" in res.output


def test_resume_before_a_decision_is_refused(tmp_path):
    req, fixture = files(tmp_path, open_questions=True)
    common = base_args(tmp_path, fixture)
    invoke(["run", str(req), "--run-id", "r1", "--until", "executing", *common])
    res = CliRunner().invoke(main, ["resume", "r1", *common])
    assert res.exit_code == 1 and "has no decision yet" in res.output


def test_invalid_decision_is_rejected_by_the_cli(tmp_path):
    res = CliRunner().invoke(
        main, ["approve", "x", "--decision", "maybe", "--runs-dir", str(tmp_path)]
    )
    assert res.exit_code == 2


def test_unknown_approval_and_unknown_run(tmp_path):
    runs = ["--runs-dir", str(tmp_path)]
    res = CliRunner().invoke(main, ["approve", "nope", "--decision", "approve", *runs])
    assert res.exit_code == 1 and "no approval request" in res.output
    res = CliRunner().invoke(main, ["report", "ghost", *runs])
    assert res.exit_code == 1 and "not found" in res.output


def test_duplicate_run_id_is_refused(tmp_path):
    req, fixture = files(tmp_path)
    args = run_args(tmp_path, req, fixture)
    invoke(args)
    res = CliRunner().invoke(main, args)
    assert res.exit_code == 1 and "already exists" in res.output


def test_a_stage_the_provider_cannot_serve_fails_the_run_with_exit_code_1(tmp_path):
    req, fixture = files(tmp_path)
    res = CliRunner().invoke(
        main, ["run", str(req), "--run-id", "r1", *base_args(tmp_path, fixture)]
    )
    assert res.exit_code == 1
    assert "failed" in res.output and "fixture has no response" in res.output


def test_missing_api_key_is_a_clear_error_not_a_traceback(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    req, _ = files(tmp_path)
    res = CliRunner().invoke(
        main,
        [
            "run",
            str(req),
            "--run-id",
            "r1",
            "--runs-dir",
            str(tmp_path / "runs"),
            "--config",
            str(tmp_path / "none.yaml"),
        ],
    )
    assert res.exit_code == 1 and "GEMINI_API_KEY" in res.output


def test_trace_command_passes_on_the_real_repo():
    res = CliRunner().invoke(main, ["trace"])
    assert res.exit_code == 0, res.output
    assert "m0-greenfield: ok" in res.output
