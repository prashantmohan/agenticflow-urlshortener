import pytest

from agentflow.audit import AuditLog
from agentflow.config import Config, StageCfg
from agentflow.llm import BudgetGuard, LLMClient
from agentflow.llm.providers import FixtureProvider

STAGE_NAMES = ("requirements", "planner", "coder", "tester", "release")


def fixture_config(**kw) -> Config:
    stages = {s: StageCfg(model="fixture", max_in=10**7, max_out=10**7) for s in STAGE_NAMES}
    return Config(provider="fixture", stages=stages, **kw)


@pytest.fixture
def make_client(tmp_path):
    """Build an LLMClient over the fixture provider (or a replay-only client)."""

    def _make(responses, mode="live", cfg=None, audit_path=None, cache_dir=None):
        cfg = cfg or fixture_config()
        provider = FixtureProvider(responses) if mode != "replay" else None
        client = LLMClient(
            provider=provider,
            mode=mode,
            guard=BudgetGuard.from_config(cfg),
            cache_dir=cache_dir or tmp_path / "cache",
            audit=AuditLog(audit_path or tmp_path / "client-audit.jsonl"),
        )
        return client, provider, cfg

    return _make
