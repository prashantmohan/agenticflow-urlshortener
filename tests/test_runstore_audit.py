import json

import pytest

from agentflow.audit import AuditLog, redact
from agentflow.runstore import RunExists, RunNotFound, RunStore, list_runs
from agentflow.schemas import Spec
from tests.helpers import spec_dict


def test_create_load_save_roundtrip(tmp_path):
    store = RunStore(tmp_path, "r1")
    state = store.create("greenfield", "build it")
    assert state.status == "running" and state.stage == "created"
    assert store.requirement_text() == "build it"

    state.stage = "specifying"
    store.save(state)
    reloaded = RunStore(tmp_path, "r1").load()  # a fresh object, as after a process restart
    assert reloaded.stage == "specifying"
    assert not list(store.dir.glob("*.tmp"))


def test_duplicate_run_id_refused(tmp_path):
    RunStore(tmp_path, "r1").create("greenfield", "x")
    with pytest.raises(RunExists):
        RunStore(tmp_path, "r1").create("greenfield", "x")


def test_missing_run_raises(tmp_path):
    with pytest.raises(RunNotFound):
        RunStore(tmp_path, "nope").load()


def test_write_and_read_model(tmp_path):
    store = RunStore(tmp_path, "r1")
    store.create("greenfield", "x")
    store.write_model("spec.json", Spec.model_validate(spec_dict()))
    assert store.read_model("spec.json", Spec).summary == "Tiny shortener"


def test_list_runs(tmp_path):
    RunStore(tmp_path, "b").create("greenfield", "x")
    RunStore(tmp_path, "a").create("greenfield", "x")
    assert list_runs(tmp_path) == ["a", "b"]
    assert list_runs(tmp_path / "missing") == []


def test_audit_appends_and_reads(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.log("one", n=1)
    log.log("two", n=2)
    events = log.read()
    assert [e["event"] for e in events] == ["one", "two"]
    assert all("ts" in e for e in events)


@pytest.mark.parametrize(
    "secret",
    [
        "AIzaSyA1234567890abcdefghijklmnop",
        "sk-ant-api03-abcdefghijklmnop",
        "Bearer abcdefghijklmnopqrstuvwx",
        "api_key=hunter2hunter2",
        'password: "swordfish"',
    ],
)
def test_secrets_are_redacted_before_writing(tmp_path, secret):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.log("llm_call", note=f"sent {secret} to provider", nested={"items": [secret]})
    raw = (tmp_path / "audit.jsonl").read_text()
    assert "[REDACTED]" in raw
    for fragment in ("AIzaSy", "sk-ant-api03", "abcdefghijklmnopqrstuvwx", "hunter2", "swordfish"):
        assert fragment not in raw
    json.loads(raw.splitlines()[0])  # still valid JSON


def test_redact_leaves_normal_text_alone():
    assert redact("tokens_in 120, stage planning") == "tokens_in 120, stage planning"
    assert redact({"a": [1, "ok"]}) == {"a": [1, "ok"]}
