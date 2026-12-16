"""T201, T202 / OR-202, OR-204, OR-206: conflicts, answers, defaults, recorded sources."""

import pytest

from agentflow import clarify
from agentflow.config import Config
from agentflow.gates import ambiguity_summary, evaluate_spec
from agentflow.schemas import Spec
from tests.helpers import spec_dict


def spec_with(conflict=True, questions=True):
    d = spec_dict(open_questions=questions)
    if questions:
        d["open_questions"].append(
            {
                "id": "Q-2",
                "question": "Which SSO?",
                "options": ["none", "Google"],
                "recommended_default": "none",
                "blocks": ["FR-1"],
            }
        )
    if conflict:
        d["conflicts"] = [
            {
                "id": "C-1",
                "statement": "enterprise-ready vs no paid services",
                "between": ["seed", "constraint: no card"],
                "options": ["free tier", "paid"],
                "recommended_default": "free tier",
            }
        ]
    return Spec.model_validate(d)


def test_a_conflict_alone_opens_the_ambiguity_gate():
    gate = evaluate_spec(spec_with(questions=False), Config())
    assert gate and gate.reason == "ambiguity" and "C-1" in gate.summary


def test_summary_lists_every_question_option_default_and_conflict():
    text = ambiguity_summary(spec_with())
    for needle in ("Q-1", "301 | 302", "default: 302", "Q-2", "none | Google", "C-1", "free tier"):
        assert needle in text


def test_duplicate_conflict_ids_are_rejected():
    d = spec_dict()
    d["conflicts"] = [{"id": "C-1", "statement": "a"}, {"id": "C-1", "statement": "b"}]
    with pytest.raises(ValueError):
        Spec.model_validate(d)


def test_parse_answers_ignores_noise_and_is_case_insensitive():
    got = clarify.parse_answers("thanks!\nq-1: 301\n  C-1 = paid\nQ-2:\nnot an answer")
    assert got == {"Q-1": "301", "C-1": "paid"}


def test_unanswered_items_take_their_default_and_say_so():
    decisions = {d.id: d for d in clarify.resolve("Q-1: 301", spec_with())}
    assert decisions["Q-1"].source == "human" and decisions["Q-1"].answer == "301"
    assert decisions["Q-2"].source == "default" and decisions["Q-2"].answer == "none"
    assert decisions["C-1"].source == "default" and decisions["C-1"].answer == "free tier"


def test_an_empty_comment_accepts_every_default():
    assert {d.source for d in clarify.resolve("", spec_with())} == {"default"}


@pytest.mark.parametrize(
    "given,expected",
    [
        ("1", "301"),
        ("B", "302"),
        ("default", "302"),
        ("302", "302"),
        ("whatever the team prefers", "whatever the team prefers"),
    ],
)
def test_answers_can_be_an_option_by_text_position_or_letter_or_free_text(given, expected):
    d = next(x for x in clarify.resolve(f"Q-1: {given}", spec_with()) if x.id == "Q-1")
    assert d.answer == expected


def test_apply_closes_what_was_decided_even_if_the_model_kept_it():
    spec = spec_with()
    decisions = clarify.resolve("Q-1: 301", spec)
    revised = clarify.apply(spec, decisions, earlier=[])
    assert revised.open_questions == [] and revised.conflicts == []
    assert {d.id for d in revised.decisions} == {"Q-1", "Q-2", "C-1"}


def test_a_question_the_model_adds_in_the_revision_stays_open():
    spec = spec_with(conflict=False)
    decisions = clarify.resolve("", spec)
    spec.open_questions.append(spec.open_questions[0].model_copy(update={"id": "Q-9"}))
    revised = clarify.apply(spec, decisions, earlier=[])
    assert [q.id for q in revised.open_questions] == ["Q-9"]
