"""JSON agent harness: parse, schema-validate, repair within a bound (OR-13)."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ..audit import AuditLog
from ..llm import LLMClient, LLMRequest

T = TypeVar("T", bound=BaseModel)


class AgentOutputError(Exception):
    def __init__(self, stage: str, errors: list[str]):
        super().__init__(f"{stage} agent output rejected after repairs: {'; '.join(errors[:3])}")
        self.stage = stage
        self.errors = errors


def extract_json(text: str) -> str:
    """Pull the JSON object out of a model answer (fenced, or surrounded by prose)."""
    body = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", body, re.S)
    if fence:
        body = fence.group(1).strip()
    start, end = body.find("{"), body.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the answer")
    return body[start : end + 1]


def _summarize(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        out = []
        for e in exc.errors():
            where = ".".join(str(p) for p in e["loc"]) or "(root)"
            out.append(f"{where}: {e['msg']}")
        return out
    return [str(exc)]


def run_json_agent(
    client: LLMClient,
    audit: AuditLog,
    *,
    stage: str,
    model: str,
    system: str,
    prompt: str,
    schema: type[T],
    validate: Callable[[T], list[str]] | None = None,
    max_repairs: int = 2,
    max_output_tokens: int = 4096,
) -> T:
    """Ask for JSON, check it against `schema` and `validate`, and repair a bounded number of times.

    `validate` returns deterministic error strings (for example plan coverage gaps), so the
    model's own claim of completeness is never trusted.
    """
    attempt_prompt = prompt
    errors: list[str] = []
    for attempt in range(max_repairs + 1):
        resp = client.complete(
            LLMRequest(
                stage=stage,
                model=model,
                system=system,
                prompt=attempt_prompt,
                max_output_tokens=max_output_tokens,
            )
        )
        try:
            obj = schema.model_validate_json(extract_json(resp.text))
            errors = validate(obj) if validate else []
        except (ValidationError, ValueError) as exc:
            errors = _summarize(exc)
        if not errors:
            return obj
        audit.log("agent_repair", stage=stage, attempt=attempt + 1, errors=errors[:10])
        attempt_prompt = (
            prompt
            + "\n\n## Your previous answer was rejected\n"
            + "\n".join(f"- {e}" for e in errors[:10])
            + "\n\nReturn the corrected JSON object only."
        )
    raise AgentOutputError(stage, errors)
