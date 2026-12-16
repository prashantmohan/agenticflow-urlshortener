"""Configuration: stage models and caps, prices, gate thresholds (OR-05, OR-06)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from .schemas import GateReason


class StageCfg(BaseModel):
    model: str
    max_in: int
    max_out: int


class Price(BaseModel):
    input_per_mtok: float
    output_per_mtok: float


def default_stages() -> dict[str, StageCfg]:
    m = "gemini-flash-latest"  # alias is unverified; override it in agentflow.yaml
    return {
        "requirements": StageCfg(model=m, max_in=20_000, max_out=6_000),
        "planner": StageCfg(model=m, max_in=30_000, max_out=8_000),
        "coder": StageCfg(model=m, max_in=150_000, max_out=50_000),
        "tester": StageCfg(model=m, max_in=100_000, max_out=25_000),
        "release": StageCfg(model=m, max_in=30_000, max_out=8_000),
    }


def default_pricing() -> dict[str, Price]:
    """USD per million tokens. Anything not listed is refused by the budget guard."""
    return {
        "gemini-flash-latest": Price(input_per_mtok=0, output_per_mtok=0),  # free tier
        "fixture": Price(input_per_mtok=0, output_per_mtok=0),
        "offline": Price(input_per_mtok=0, output_per_mtok=0),
        "claude-haiku-5-5": Price(input_per_mtok=0.10, output_per_mtok=0.50),
        "claude-sonnet-5-5": Price(input_per_mtok=2.0, output_per_mtok=10.0),
        "claude-opus-5-5": Price(input_per_mtok=4.0, output_per_mtok=20.0),
    }


class Config(BaseModel):
    provider: Literal["gemini", "anthropic", "fixture", "offline"] = "gemini"
    offline_bundle: str | None = None  # directory with bundle.json; default is the built-in one
    mode: Literal["live", "record", "replay"] = "live"
    stages: dict[str, StageCfg] = Field(default_factory=default_stages)
    pricing: dict[str, Price] = Field(default_factory=default_pricing)
    run_cap_usd: float = 3.0
    soft_limit_pct: int = 80
    daily_request_cap: int | None = None
    confidence_threshold: float = 0.7
    max_fix_attempts: int = 3
    max_repairs: int = 2
    max_rejections: int = 3
    max_steps: int = 500
    max_parallel: int = 3  # coder branches run at once; 1 turns parallelism off
    rollback_on_failure: bool = True
    release_docker: bool = False  # run `docker build` in the release stage
    risky_paths: list[str] = Field(
        default_factory=lambda: ["migrations/**", "**/migrations/**", "**/alembic/**", "**/*.sql"]
    )
    auto_approve: list[GateReason] = Field(default_factory=list)


PROVIDERS = ("gemini", "anthropic", "fixture", "offline")


def load_config(path: Path | str | None, env: Mapping[str, str] | None = None) -> Config:
    """Precedence, lowest first: defaults, the yaml file, AGENTFLOW_* environment variables.
    Command-line flags are applied by the caller and win over all of these."""
    if path is None or not Path(path).exists():
        cfg = Config()
    else:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        cfg = Config.model_validate(data)
    env = os.environ if env is None else env
    chosen = env.get("AGENTFLOW_PROVIDER")
    if chosen:
        if chosen not in PROVIDERS:
            raise ValueError(f"AGENTFLOW_PROVIDER must be one of {', '.join(PROVIDERS)}")
        cfg.provider = chosen  # type: ignore[assignment]
    if env.get("AGENTFLOW_OFFLINE_BUNDLE"):
        cfg.offline_bundle = env["AGENTFLOW_OFFLINE_BUNDLE"]
    return cfg
