import json

import pytest

from agentflow.audit import AuditLog
from agentflow.config import Config, Price, StageCfg
from agentflow.llm import (
    BudgetExceeded,
    BudgetGuard,
    LLMClient,
    LLMRequest,
    ProviderError,
    RateLimited,
    ReplayMiss,
)
from agentflow.llm.providers import (
    AnthropicProvider,
    FixtureProvider,
    GeminiProvider,
    make_provider,
)


def guard(**kw):
    args = dict(
        stages={"planner": StageCfg(model="fixture", max_in=10_000, max_out=10_000)},
        pricing={"fixture": Price(input_per_mtok=0, output_per_mtok=0)},
        run_cap_usd=1.0,
    )
    args.update(kw)
    return BudgetGuard(**args)


def req(prompt="hello", stage="planner"):
    return LLMRequest(stage=stage, model="fixture", system="sys", prompt=prompt)


def client(tmp_path, provider, mode):
    return LLMClient(
        provider=provider,
        mode=mode,
        guard=guard(),
        cache_dir=tmp_path / "cache",
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )


def test_record_then_replay_returns_identical_text_with_no_provider(tmp_path):
    live = FixtureProvider({"planner": ["the plan"]})
    recorded = client(tmp_path, live, "record").complete(req())
    assert recorded.text == "the plan" and not recorded.cached

    replayed = client(tmp_path, None, "replay").complete(req())
    assert replayed.text == "the plan"
    assert replayed.cached
    assert len(live.calls) == 1  # replay did not touch the provider


def test_replay_miss_fails_loudly(tmp_path):
    with pytest.raises(ReplayMiss, match="never calls a provider"):
        client(tmp_path, None, "replay").complete(req("never recorded"))


def test_live_mode_does_not_write_a_cache(tmp_path):
    client(tmp_path, FixtureProvider({"planner": ["x"]}), "live").complete(req())
    assert not (tmp_path / "cache").exists()


def test_non_replay_mode_requires_a_provider(tmp_path):
    with pytest.raises(ValueError):
        client(tmp_path, None, "live")


def test_cache_key_depends_on_prompt_and_stage(tmp_path):
    assert req("a").key() != req("b").key()
    assert req("a", "planner").key() != req("a", "coder").key()


def test_budget_blocks_the_call_before_the_provider(tmp_path):
    provider = FixtureProvider({"planner": ["x"]})
    c = LLMClient(
        provider=provider,
        mode="live",
        guard=guard(stages={"planner": StageCfg(model="fixture", max_in=1, max_out=1)}),
        cache_dir=tmp_path / "cache",
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    c.complete(req("long enough prompt to exceed one token"))  # first call is allowed, then spent
    with pytest.raises(BudgetExceeded):
        c.complete(req("second"))
    assert len(provider.calls) == 1


def test_every_call_is_audited_and_replay_costs_nothing(tmp_path):
    client(tmp_path, FixtureProvider({"planner": ["x"]}), "record").complete(req())
    client(tmp_path, None, "replay").complete(req())
    events = [e for e in AuditLog(tmp_path / "audit.jsonl").read() if e["event"] == "llm_call"]
    assert [e["cached"] for e in events] == [False, True]
    assert events[1]["cost_usd"] == 0.0


def test_soft_warning_logged_once(tmp_path):
    g = guard(stages={"planner": StageCfg(model="fixture", max_in=100, max_out=10_000)})
    c = LLMClient(
        provider=FixtureProvider(lambda r: "y" * 4),
        mode="live",
        guard=g,
        cache_dir=tmp_path / "cache",
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    # ~85 estimated input tokens: 80% of the 100 cap
    c.complete(LLMRequest(stage="planner", model="fixture", system="", prompt="p" * 340))
    assert g.status("planner") == "soft"
    events = AuditLog(tmp_path / "audit.jsonl").read()
    assert sum(e["event"] == "budget_soft" for e in events) == 1


# ---- REST providers against a fake HTTP session -------------------------------------------


class FakeResp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, resp):
        self.resp = resp
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self.resp


def test_gemini_parses_text_and_usage():
    sess = FakeSession(
        FakeResp(
            payload={
                "candidates": [{"content": {"parts": [{"text": "he"}, {"text": "llo"}]}}],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 3},
            }
        )
    )
    out = GeminiProvider("KEY", session=sess).complete(req())
    assert (out.text, out.tokens_in, out.tokens_out) == ("hello", 12, 3)
    call = sess.calls[0]
    assert call["url"].endswith("/models/fixture:generateContent")
    assert call["headers"]["x-goog-api-key"] == "KEY"
    assert call["json"]["systemInstruction"]["parts"][0]["text"] == "sys"


def test_anthropic_parses_text_and_usage():
    sess = FakeSession(
        FakeResp(
            payload={
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": "ok"}],
                "usage": {"input_tokens": 7, "output_tokens": 2},
            }
        )
    )
    out = AnthropicProvider("KEY", session=sess).complete(req())
    assert (out.text, out.tokens_in, out.tokens_out, out.model) == ("ok", 7, 2, "claude-sonnet-5-5")
    call = sess.calls[0]
    assert call["url"].endswith("/v1/messages")
    assert call["headers"]["x-api-key"] == "KEY"
    assert call["headers"]["anthropic-version"] == "2023-06-01"


@pytest.mark.parametrize("cls", [GeminiProvider, AnthropicProvider])
def test_http_429_maps_to_rate_limited(cls):
    with pytest.raises(RateLimited):
        cls("KEY", session=FakeSession(FakeResp(status=429))).complete(req())


@pytest.mark.parametrize("cls", [GeminiProvider, AnthropicProvider])
def test_other_http_errors_map_to_provider_error(cls):
    with pytest.raises(ProviderError, match="HTTP 500"):
        cls("KEY", session=FakeSession(FakeResp(status=500, text="boom"))).complete(req())


def test_gemini_without_candidates_is_an_error():
    with pytest.raises(ProviderError, match="no candidates"):
        GeminiProvider("KEY", session=FakeSession(FakeResp(payload={}))).complete(req())


def test_make_provider_reads_key_from_environment_only(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="GEMINI_API_KEY"):
        make_provider(Config(provider="gemini"))
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    assert make_provider(Config(provider="gemini")).name == "gemini"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "abc")
    assert make_provider(Config(provider="anthropic")).name == "anthropic"
    assert make_provider(Config(provider="fixture"), fixture={}).name == "fixture"


def test_cache_files_never_contain_secrets(tmp_path):
    provider = FixtureProvider(
        {"planner": ["key AIzaSyA1234567890abcdefghijkl and sk-ant-abcdef123456"]}
    )
    client(tmp_path, provider, "record").complete(req())
    raw = "".join(p.read_text() for p in (tmp_path / "cache").glob("*.json"))
    assert "AIzaSy" not in raw and "sk-ant-abc" not in raw
    json.loads(raw)


def test_recording_keeps_ordinary_code_verbatim_but_still_redacts_real_keys(tmp_path, make_client):
    code = "def f(secret: str, token: int) -> str:\n    return secret\n"
    leaked = "AIza" + "x" * 30
    client, _, _ = make_client({"coder": [code, leaked]}, mode="record", cache_dir=tmp_path / "rec")
    req = LLMRequest(stage="coder", model="fixture", system="s", prompt="p", max_output_tokens=10)
    client.complete(req)
    client.complete(
        LLMRequest(stage="coder", model="fixture", system="s", prompt="q", max_output_tokens=10)
    )
    replay, _, _ = make_client({}, mode="replay", cache_dir=tmp_path / "rec")
    assert replay.complete(req).text == code  # a faithful replay of what was recorded
    saved = "".join(p.read_text() for p in (tmp_path / "rec").iterdir())
    assert leaked not in saved and "AIza" not in saved.replace("[REDACTED]", "")
