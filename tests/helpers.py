"""Shared builders for tests: a small valid spec and a plan that covers it."""

from __future__ import annotations

import copy
from typing import Any


def spec_dict(*, open_questions: bool = False, confidence: float = 0.9) -> dict[str, Any]:
    d: dict[str, Any] = {
        "version": 1,
        "scenario": "greenfield",
        "summary": "Tiny shortener",
        "requirements": [
            {
                "id": "FR-1",
                "kind": "functional",
                "text": "Create a short link",
                "priority": "must",
                "acceptance_criteria": [
                    {"id": "AC-1", "description": "POST returns a code", "verification": "api_test"}
                ],
            },
            {
                "id": "NFR-1",
                "kind": "non_functional",
                "text": "Fast redirects",
                "priority": "must",
                "acceptance_criteria": [
                    {
                        "id": "AC-2",
                        "description": "p95 under 50 ms",
                        "verification": "load_test",
                        "measurable_target": "p95 < 50ms",
                    }
                ],
            },
        ],
        "assumptions": [],
        "open_questions": [],
        "out_of_scope": ["payments"],
        "confidence": confidence,
    }
    if open_questions:
        d["open_questions"] = [
            {
                "id": "Q-1",
                "question": "301 or 302?",
                "why_it_matters": "analytics accuracy",
                "options": ["301", "302"],
                "recommended_default": "302",
                "blocks": ["FR-1"],
            }
        ]
    return d


def plan_dict(*, cover_all: bool = True) -> dict[str, Any]:
    d: dict[str, Any] = {
        "spec_version": 1,
        "tasks": [
            {
                "id": "T1",
                "title": "Create endpoint",
                "file_scope": ["app/links.py", "tests/test_links.py"],
                "satisfies": ["AC-1"],
                "definition_of_done": ["tests pass"],
            },
            {
                "id": "T2",
                "title": "Redirect and load test",
                "depends_on": ["T1"],
                "file_scope": ["app/redirect.py", "tests/**"],
                "satisfies": ["AC-2"],
            },
        ],
    }
    if not cover_all:
        d["tasks"][1]["satisfies"] = []
    return copy.deepcopy(d)
