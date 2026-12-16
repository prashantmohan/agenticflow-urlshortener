"""Providers. Gemini and Anthropic use their REST APIs through `requests` (no SDK needed).

The REST providers are unit-tested against a fake HTTP session only. They have not been
exercised against the live services in this build.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import requests

from ..config import Config
from .base import LLMRequest, LLMResponse, ProviderError, RateLimited


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class FixtureProvider:
    """Deterministic canned responses for tests and demos. Never a real model.

    `responses` maps a stage to a list consumed in order, or a callable (request -> text).
    """

    name = "fixture"

    def __init__(self, responses: dict[str, list[str]] | Callable[[LLMRequest], str]):
        self._responses = responses
        self._counts: dict[str, int] = {}
        self.calls: list[LLMRequest] = []

    def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        if callable(self._responses):
            text = self._responses(req)
        else:
            queue = self._responses.get(req.stage, [])
            i = self._counts.get(req.stage, 0)
            if i >= len(queue):
                raise ProviderError(f"fixture has no response #{i + 1} for stage '{req.stage}'")
            self._counts[req.stage] = i + 1
            text = queue[i]
        return LLMResponse(
            text=text,
            tokens_in=_estimate_tokens(req.system + req.prompt),
            tokens_out=_estimate_tokens(text),
            model="fixture",
        )


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout: float = 120,
        session: Any = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def complete(self, req: LLMRequest) -> LLMResponse:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": [{"role": "user", "parts": [{"text": req.prompt}]}],
            "generationConfig": {"maxOutputTokens": req.max_output_tokens},
        }
        resp = self.session.post(
            f"{self.base_url}/models/{req.model}:generateContent",
            headers={"x-goog-api-key": self.api_key, "content-type": "application/json"},
            json=body,
            timeout=self.timeout,
        )
        if resp.status_code == 429:
            raise RateLimited("gemini rate limit (HTTP 429)")
        if resp.status_code >= 400:
            raise ProviderError(f"gemini HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as exc:
            raise ProviderError(f"gemini returned no candidates: {str(data)[:200]}") from exc
        text = "".join(p.get("text", "") for p in parts)
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            tokens_in=int(usage.get("promptTokenCount", _estimate_tokens(req.prompt))),
            tokens_out=int(usage.get("candidatesTokenCount", _estimate_tokens(text))),
            model=req.model,
        )


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 120,
        session: Any = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def complete(self, req: LLMRequest) -> LLMResponse:
        body: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.max_output_tokens,
            "system": req.system,
            "messages": [{"role": "user", "content": req.prompt}],
        }
        resp = self.session.post(
            f"{self.base_url}/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
            timeout=self.timeout,
        )
        if resp.status_code == 429:
            raise RateLimited("anthropic rate limit (HTTP 429)")
        if resp.status_code >= 400:
            raise ProviderError(f"anthropic HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = data.get("usage", {})
        return LLMResponse(
            text=text,
            tokens_in=int(usage.get("input_tokens", _estimate_tokens(req.prompt))),
            tokens_out=int(usage.get("output_tokens", _estimate_tokens(text))),
            model=data.get("model", req.model),
        )


def make_provider(cfg: Config, *, fixture: dict[str, list[str]] | None = None) -> Any:
    """Build the provider named in the config. Keys come from the environment only."""
    if cfg.provider == "fixture":
        if fixture is None:
            raise ProviderError("provider 'fixture' needs a fixture file")
        return FixtureProvider(fixture)
    if cfg.provider == "offline":
        from ..offline import OfflineProvider

        return OfflineProvider(cfg.offline_bundle)
    env = "GEMINI_API_KEY" if cfg.provider == "gemini" else "ANTHROPIC_API_KEY"
    key = os.environ.get(env)
    if not key:
        raise ProviderError(f"set {env} in the environment (see .env.example)")
    return GeminiProvider(key) if cfg.provider == "gemini" else AnthropicProvider(key)
