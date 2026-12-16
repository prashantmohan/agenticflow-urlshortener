import pytest
from pydantic import BaseModel

from agentflow.agents.base import AgentOutputError, extract_json, run_json_agent
from agentflow.audit import AuditLog


class Out(BaseModel):
    n: int
    label: str = "x"


def test_extract_json_handles_fences_and_chatter():
    assert extract_json('{"n": 1}') == '{"n": 1}'
    assert extract_json('```json\n{"n": 1}\n```') == '{"n": 1}'
    assert extract_json('Sure! Here you go:\n{"n": 1}\nHope that helps.') == '{"n": 1}'
    assert extract_json('```\n{"n": {"a": 1}}\n```') == '{"n": {"a": 1}}'


def test_extract_json_rejects_answers_without_an_object():
    with pytest.raises(ValueError, match="no JSON object"):
        extract_json("I cannot do that.")


def run(make_client, tmp_path, answers, **kw):
    client, provider, cfg = make_client({"planner": answers})
    audit = AuditLog(tmp_path / "audit.jsonl")
    out = run_json_agent(
        client,
        audit,
        stage="planner",
        model="fixture",
        system="sys",
        prompt="make json",
        schema=Out,
        **kw,
    )
    return out, provider, audit


def test_valid_first_answer_needs_no_repair(make_client, tmp_path):
    out, provider, audit = run(make_client, tmp_path, ['{"n": 7}'])
    assert out.n == 7 and len(provider.calls) == 1
    assert audit.read() == []


def test_bad_answer_is_repaired_and_the_reasons_are_sent_back(make_client, tmp_path):
    out, provider, audit = run(make_client, tmp_path, ['{"n": "seven"}', '{"n": 7}'])
    assert out.n == 7 and len(provider.calls) == 2
    retry_prompt = provider.calls[1].prompt
    assert "previous answer was rejected" in retry_prompt and "n:" in retry_prompt
    assert [e["event"] for e in audit.read()] == ["agent_repair"]


def test_non_json_answer_is_repaired(make_client, tmp_path):
    out, _, _ = run(make_client, tmp_path, ["sorry, no", '{"n": 1}'])
    assert out.n == 1


def test_exhaustion_raises_after_exactly_max_repairs_plus_one_calls(make_client, tmp_path):
    client, provider, _ = make_client({"planner": ["bad"] * 10})
    with pytest.raises(AgentOutputError, match="rejected after repairs"):
        run_json_agent(
            client,
            AuditLog(tmp_path / "audit.jsonl"),
            stage="planner",
            model="fixture",
            system="s",
            prompt="p",
            schema=Out,
            max_repairs=2,
        )
    assert len(provider.calls) == 3  # first attempt + 2 repairs, never more


def test_zero_repairs_means_one_attempt(make_client, tmp_path):
    client, provider, _ = make_client({"planner": ["bad", '{"n": 1}']})
    with pytest.raises(AgentOutputError):
        run_json_agent(
            client,
            AuditLog(tmp_path / "audit.jsonl"),
            stage="planner",
            model="fixture",
            system="s",
            prompt="p",
            schema=Out,
            max_repairs=0,
        )
    assert len(provider.calls) == 1


def test_deterministic_validator_errors_trigger_repair_even_when_schema_is_fine(
    make_client, tmp_path
):
    def must_be_even(o: Out) -> list[str]:
        return [] if o.n % 2 == 0 else [f"n={o.n} is odd"]

    out, provider, _ = run(make_client, tmp_path, ['{"n": 3}', '{"n": 4}'], validate=must_be_even)
    assert out.n == 4
    assert "n=3 is odd" in provider.calls[1].prompt
