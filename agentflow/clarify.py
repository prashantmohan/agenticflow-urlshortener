"""Answering an ambiguity gate (OR-204, OR-205).

A person answers with comment lines such as `Q-1: B` or `C-1: default`. Anything unanswered takes
the recommended default, and the source of every answer (human or default) is recorded. The
harness, not the model, removes answered questions and conflicts from the revised spec.
"""

from __future__ import annotations

import re

from .schemas import Decision, Spec

LINE = re.compile(r"^\s*([QC]-\d+)\s*[:=]\s*(.*?)\s*$", re.IGNORECASE)
MAX_ROUNDS = 2


def parse_answers(comment: str) -> dict[str, str]:
    answers: dict[str, str] = {}
    for line in (comment or "").splitlines():
        m = LINE.match(line)
        if m and m.group(2):
            answers[m.group(1).upper()] = m.group(2)
    return answers


def _pick(answer: str, options: list[str], default: str) -> str:
    low = answer.strip().lower()
    if low in ("default", "yes", "ok", "recommended"):
        return default or answer
    for opt in options:  # an option by its exact text, or by its position (1, 2, ... or A, B, ...)
        if low == opt.strip().lower():
            return opt
    if low.isdigit() and 1 <= int(low) <= len(options):
        return options[int(low) - 1]
    if len(low) == 1 and low.isalpha() and 0 <= ord(low) - 97 < len(options):
        return options[ord(low) - 97]
    return answer.strip()


def resolve(comment: str, spec: Spec) -> list[Decision]:
    """One decision per open question and conflict, from the comment or the default."""
    given = parse_answers(comment)
    decisions: list[Decision] = []
    for q in spec.open_questions:
        if q.id in given:
            decisions.append(Decision(id=q.id, question=q.question, source="human",
                                      answer=_pick(given[q.id], q.options, q.recommended_default)))
        else:
            decisions.append(Decision(id=q.id, question=q.question, source="default",
                                      answer=q.recommended_default or "no default; assume minimal"))
    for c in spec.conflicts:
        if c.id in given:
            decisions.append(Decision(id=c.id, question=c.statement, source="human",
                                      answer=_pick(given[c.id], c.options, c.recommended_default)))
        else:
            decisions.append(Decision(id=c.id, question=c.statement, source="default",
                                      answer=c.recommended_default or "no default; assume minimal"))
    return decisions


def prompt_block(decisions: list[Decision]) -> str:
    lines = ["## Human decisions (apply them; do not ask these again)"]
    lines += [f"- {d.id} [{d.source}] {d.question} => {d.answer}" for d in decisions]
    return "\n" + "\n".join(lines)


def apply(spec: Spec, decisions: list[Decision], earlier: list[Decision]) -> Spec:
    """Deterministically close what was decided, whatever the model returned."""
    answered = {d.id for d in decisions}
    spec.open_questions = [q for q in spec.open_questions if q.id not in answered]
    spec.conflicts = [c for c in spec.conflicts if c.id not in answered]
    spec.decisions = [*earlier, *decisions]
    return spec
