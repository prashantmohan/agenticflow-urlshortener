import pytest

from agentflow.config import Config
from agentflow.gates import (
    HUMAN_ONLY,
    deploy_gate,
    evaluate_retries,
    evaluate_spec,
    evaluate_task,
    is_auto_approvable,
)
from agentflow.schemas import Spec, Task
from tests.helpers import spec_dict


def spec(**kw):
    return Spec.model_validate(spec_dict(**kw))


def task(**kw):
    base = {"id": "T1", "title": "t", "file_scope": ["app/**"]}
    base.update(kw)
    return Task.model_validate(base)


def test_clean_spec_passes_the_gate():
    assert evaluate_spec(spec(), Config()) is None


def test_open_questions_trigger_ambiguity():
    g = evaluate_spec(spec(open_questions=True), Config())
    assert g and g.reason == "ambiguity" and "Q-1" in g.summary


def test_ambiguity_wins_over_low_confidence():
    g = evaluate_spec(spec(open_questions=True, confidence=0.1), Config())
    assert g and g.reason == "ambiguity"


def test_low_confidence_triggers_below_threshold_only():
    cfg = Config(confidence_threshold=0.7)
    assert evaluate_spec(spec(confidence=0.69), cfg).reason == "low_confidence"
    assert evaluate_spec(spec(confidence=0.7), cfg) is None


def test_low_confidence_assumption_needing_approval_triggers():
    d = spec_dict()
    d["assumptions"] = [
        {"id": "A-1", "statement": "302", "confidence": "low", "needs_approval": True}
    ]
    g = evaluate_spec(Spec.model_validate(d), Config())
    assert g and g.reason == "low_confidence" and "assumption" in g.summary


def test_low_confidence_assumption_not_needing_approval_is_fine():
    d = spec_dict()
    d["assumptions"] = [
        {"id": "A-1", "statement": "302", "confidence": "low", "needs_approval": False}
    ]
    assert evaluate_spec(Spec.model_validate(d), Config()) is None


def test_ordinary_task_change_passes():
    assert evaluate_task(task(), ["app/links.py"], [], Config()) is None


def test_high_risk_task_triggers():
    g = evaluate_task(task(risk="high", risk_reasons=["schema_change"]), [], [], Config())
    assert g and g.reason == "risky_change" and g.task_id == "T1"
    assert "schema_change" in g.summary


@pytest.mark.parametrize(
    "path", ["migrations/001_init.py", "app/migrations/002.py", "db/schema.sql"]
)
def test_risky_paths_trigger_even_on_a_low_risk_task(path):
    g = evaluate_task(task(file_scope=["**"]), [path], [], Config())
    assert g and g.reason == "risky_change" and path in g.summary


def test_deleting_files_triggers():
    g = evaluate_task(task(), [], ["app/old.py"], Config())
    assert g and "deletes files" in g.summary


def test_retries_exhausted_at_the_limit():
    cfg = Config(max_fix_attempts=3)
    assert evaluate_retries(task(attempts=2), cfg) is None
    g = evaluate_retries(task(attempts=3), cfg, "pytest failed")
    assert g and g.reason == "retries_exhausted" and "pytest failed" in g.summary


def test_deploy_gate_always_exists():
    assert deploy_gate("render").reason == "deploy"


def test_human_only_reasons_are_never_auto_approvable_even_if_configured():
    cfg = Config(auto_approve=["deploy", "ambiguity", "budget", "low_confidence"])
    for reason in HUMAN_ONLY:
        assert not is_auto_approvable(reason, cfg)
    assert is_auto_approvable("low_confidence", cfg)


def test_auto_approval_is_off_by_default():
    for reason in ("low_confidence", "risky_change", "retries_exhausted"):
        assert not is_auto_approvable(reason, Config())
