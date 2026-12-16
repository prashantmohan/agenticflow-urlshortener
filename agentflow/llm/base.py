from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    pass


class RateLimited(ProviderError):
    """The provider returned HTTP 429. The orchestrator turns this into a budget gate."""


@dataclass(frozen=True)
class LLMRequest:
    stage: str
    model: str
    system: str
    prompt: str
    max_output_tokens: int = 4096

    def key(self) -> str:
        raw = json.dumps([self.stage, self.model, self.system, self.prompt], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LLMResponse:
    text: str
    tokens_in: int
    tokens_out: int
    model: str
    cached: bool = False


class Provider(Protocol):
    name: str

    def complete(self, req: LLMRequest) -> LLMResponse: ...
