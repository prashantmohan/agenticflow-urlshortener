"""LLM client with live, record and replay modes (OR-04)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from ..audit import AuditLog, redact
from .base import LLMRequest, LLMResponse, Provider
from .budget import BudgetGuard

Mode = Literal["live", "record", "replay"]


class ReplayMiss(Exception):
    def __init__(self, req: LLMRequest, cache_dir: Path):
        super().__init__(
            f"replay miss for stage '{req.stage}' (key {req.key()[:12]}) in {cache_dir}; "
            "replay never calls a provider"
        )
        self.stage = req.stage


class LLMClient:
    def __init__(
        self,
        *,
        provider: Provider | None,
        mode: Mode,
        guard: BudgetGuard,
        cache_dir: Path,
        audit: AuditLog,
    ):
        if mode != "replay" and provider is None:
            raise ValueError(f"mode '{mode}' needs a provider")
        self.provider = provider
        self.mode = mode
        self.guard = guard
        self.cache_dir = Path(cache_dir)
        self.audit = audit

    def _cache_path(self, req: LLMRequest) -> Path:
        return self.cache_dir / f"{req.key()}.json"

    def complete(self, req: LLMRequest) -> LLMResponse:
        if self.mode == "replay":
            return self._replay(req)

        assert self.provider is not None
        self.guard.check(req.stage, req.model)
        resp = self.provider.complete(req)
        cost = self.guard.record(
            req.stage, resp.model or req.model, resp.tokens_in, resp.tokens_out
        )

        if self.mode == "record":
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "key": req.key(),
                "stage": req.stage,
                "model": resp.model,
                "provider": self.provider.name,
                "text": resp.text,
                "tokens_in": resp.tokens_in,
                "tokens_out": resp.tokens_out,
            }
            safe = redact(payload, strict=False)
            self._cache_path(req).write_text(
                json.dumps(safe, indent=2, ensure_ascii=False), encoding="utf-8"
            )

        self._log(req, resp, cost, cached=False)
        if self.guard.status(req.stage) == "soft" and req.stage not in self.guard.soft_warned:
            self.guard.soft_warned.add(req.stage)
            self.audit.log("budget_soft", stage=req.stage, snapshot=self.guard.snapshot())
        return resp

    def _replay(self, req: LLMRequest) -> LLMResponse:
        path = self._cache_path(req)
        if not path.exists():
            raise ReplayMiss(req, self.cache_dir)
        data = json.loads(path.read_text(encoding="utf-8"))
        resp = LLMResponse(
            text=data["text"],
            tokens_in=data["tokens_in"],
            tokens_out=data["tokens_out"],
            model=data["model"],
            cached=True,
        )
        self._log(req, resp, 0.0, cached=True)
        return resp

    def _log(self, req: LLMRequest, resp: LLMResponse, cost: float, *, cached: bool) -> None:
        self.audit.log(
            "llm_call",
            stage=req.stage,
            model=resp.model,
            provider=getattr(self.provider, "name", "replay"),
            tokens_in=resp.tokens_in,
            tokens_out=resp.tokens_out,
            cost_usd=round(cost, 6),
            cached=cached,
            mode=self.mode,
        )
