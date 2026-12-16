import pytest
from pydantic import ValidationError

from agentflow.schemas import Spec, TaskPlan, execution_order, plan_coverage_errors
from tests.helpers import plan_dict, spec_dict


def test_valid_spec_and_plan():
    spec = Spec.model_validate(spec_dict())
    plan = TaskPlan.model_validate(plan_dict())
    assert spec.criterion_ids() == {"AC-1", "AC-2"}
    assert execution_order(plan) == ["T1", "T2"]
    assert plan_coverage_errors(spec, plan) == []


def test_duplicate_requirement_ids_rejected():
    d = spec_dict()
    d["requirements"][1]["id"] = "FR-1"
    with pytest.raises(ValidationError, match="duplicate requirement id"):
        Spec.model_validate(d)


def test_duplicate_criterion_ids_rejected():
    d = spec_dict()
    d["requirements"][1]["acceptance_criteria"][0]["id"] = "AC-1"
    with pytest.raises(ValidationError, match="duplicate criterion id"):
        Spec.model_validate(d)


def test_requirement_needs_a_criterion():
    d = spec_dict()
    d["requirements"][0]["acceptance_criteria"] = []
    with pytest.raises(ValidationError):
        Spec.model_validate(d)


def test_confidence_bounds():
    with pytest.raises(ValidationError):
        Spec.model_validate(spec_dict(confidence=1.5))


def test_open_question_must_block_known_requirements():
    d = spec_dict(open_questions=True)
    d["open_questions"][0]["blocks"] = ["FR-99"]
    with pytest.raises(ValidationError, match="unknown requirements"):
        Spec.model_validate(d)


def test_plan_cycle_rejected():
    d = plan_dict()
    d["tasks"][0]["depends_on"] = ["T2"]
    with pytest.raises(ValidationError, match="cycle"):
        TaskPlan.model_validate(d)


def test_plan_unknown_dependency_rejected():
    d = plan_dict()
    d["tasks"][1]["depends_on"] = ["T9"]
    with pytest.raises(ValidationError, match="unknown tasks"):
        TaskPlan.model_validate(d)


def test_plan_self_dependency_rejected():
    d = plan_dict()
    d["tasks"][0]["depends_on"] = ["T1"]
    with pytest.raises(ValidationError, match="depends on itself"):
        TaskPlan.model_validate(d)


def test_task_needs_file_scope():
    d = plan_dict()
    d["tasks"][0]["file_scope"] = []
    with pytest.raises(ValidationError):
        TaskPlan.model_validate(d)


def test_duplicate_task_ids_rejected():
    d = plan_dict()
    d["tasks"][1]["id"] = "T1"
    d["tasks"][1]["depends_on"] = []
    with pytest.raises(ValidationError, match="duplicate task id"):
        TaskPlan.model_validate(d)


def test_uncovered_criterion_reported():
    spec = Spec.model_validate(spec_dict())
    plan = TaskPlan.model_validate(plan_dict(cover_all=False))
    errors = plan_coverage_errors(spec, plan)
    assert errors == ["acceptance criterion AC-2 is not covered by any task"]


def test_unknown_criterion_and_version_mismatch_reported():
    spec = Spec.model_validate(spec_dict())
    d = plan_dict()
    d["spec_version"] = 2
    d["tasks"][0]["satisfies"] = ["AC-1", "AC-77"]
    errors = plan_coverage_errors(spec, TaskPlan.model_validate(d))
    assert any("spec version" in e for e in errors)
    assert "task satisfies unknown criterion AC-77" in errors


def test_execution_order_respects_dependencies_not_listing_order():
    d = plan_dict()
    d["tasks"].reverse()  # T2 listed first but depends on T1
    assert execution_order(TaskPlan.model_validate(d)) == ["T1", "T2"]
