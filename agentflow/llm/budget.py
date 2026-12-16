"""Budget guard: per-stage token caps, per-run dollar cap, daily request cap (OR-05)."""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from ..config import Config, Price, StageCfg

Level = Literal["ok", "soft", "hard"]


class BudgetExceeded(Exception):
    def __init__(self, stage: str, detail: str):
        super().__init__(f"budget exceeded in stage '{stage}': {detail}")
        self.stage = stage
        self.detail = detail


class DailyRequestCounter:
    """Counts live provider calls per UTC day, shared across runs."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self) -> Path:
        return self.directory / f"requests-{datetime.now(UTC).date().isoformat()}.json"

    def count(self) -> int:
        p = self._path()
        return int(json.loads(p.read_text())["count"]) if p.exists() else 0

    def increment(self) -> int:
        self.directory.mkdir(parents=True, exist_ok=True)
        n = self.count() + 1
        self._path().write_text(json.dumps({"count": n}))
        return n


@dataclass
class _Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    requests: int = 0
    cost_usd: float = 0.0


class BudgetGuard:
    def __init__(
        self,
        *,
        stages: dict[str, StageCfg],
        pricing: dict[str, Price],
        run_cap_usd: float,
        soft_pct: int = 80,
        daily_request_cap: int | None = None,
        counter: DailyRequestCounter | None = None,
    ):
        self.stages = stages
        self.pricing = pricing
        self.run_cap_usd = run_cap_usd
        self.soft_frac = soft_pct / 100
        self.daily_request_cap = daily_request_cap
        self.counter = counter
        self.usage: dict[str, _Usage] = defaultdict(_Usage)
        self.soft_warned: set[str] = set()
        self._lock = threading.RLock()  # parallel Coder branches share one guard

    @classmethod
    def from_config(cls, cfg: Config, counter: DailyRequestCounter | None = None) -> BudgetGuard:
        return cls(
            stages=cfg.stages,
            pricing=cfg.pricing,
            run_cap_usd=cfg.run_cap_usd,
            soft_pct=cfg.soft_limit_pct,
            daily_request_cap=cfg.daily_request_cap,
            counter=counter,
        )

    @property
    def run_cost(self) -> float:
        return sum(u.cost_usd for u in self.usage.values())

    def price_for(self, stage: str, model: str) -> Price:
        price = self.pricing.get(model)
        if price is None:
            raise BudgetExceeded(stage, f"no known price for model '{model}'; add it to pricing")
        return price

    def _worst(self, ratios: list[float]) -> Level:
        top = max(ratios) if ratios else 0.0
        if top >= 1.0:
            return "hard"
        if top >= self.soft_frac:
            return "soft"
        return "ok"

    def status(self, stage: str) -> Level:
        cfg = self.stages.get(stage)
        if cfg is None:
            return "hard"
        u = self.usage[stage]
        ratios = [
            u.tokens_in / cfg.max_in if cfg.max_in else 1.0,
            u.tokens_out / cfg.max_out if cfg.max_out else 1.0,
            self.run_cost / self.run_cap_usd if self.run_cap_usd else 1.0,
        ]
        if self.daily_request_cap and self.counter:
            ratios.append(self.counter.count() / self.daily_request_cap)
        return self._worst(ratios)

    def check(self, stage: str, model: str) -> None:
        """Raise before a call if any limit is already at 100%, or the model is unpriced."""
        if stage not in self.stages:
            raise BudgetExceeded(stage, "no budget configured for this stage")
        self.price_for(stage, model)
        if self.status(stage) == "hard":
            u = self.usage[stage]
            cfg = self.stages[stage]
            raise BudgetExceeded(
                stage,
                f"tokens in {u.tokens_in}/{cfg.max_in}, out {u.tokens_out}/{cfg.max_out}, "
                f"run ${self.run_cost:.4f}/${self.run_cap_usd:.2f}"
                + (
                    f", requests today {self.counter.count()}/{self.daily_request_cap}"
                    if self.daily_request_cap and self.counter
                    else ""
                ),
            )

    def record(self, stage: str, model: str, tokens_in: int, tokens_out: int) -> float:
        price = self.price_for(stage, model)
        cost = (tokens_in * price.input_per_mtok + tokens_out * price.output_per_mtok) / 1_000_000
        with self._lock:
            u = self.usage[stage]
            u.tokens_in += tokens_in
            u.tokens_out += tokens_out
            u.requests += 1
            u.cost_usd += cost
            if self.counter:
                self.counter.increment()
        return cost

    def snapshot(self) -> dict[str, object]:
        return {
            "run_cost_usd": round(self.run_cost, 6),
            "stages": {
                s: {
                    "tokens_in": u.tokens_in,
                    "tokens_out": u.tokens_out,
                    "requests": u.requests,
                    "cost_usd": round(u.cost_usd, 6),
                    "status": self.status(s),
                }
                for s, u in self.usage.items()
            },
        }
