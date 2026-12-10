"""Prices, per-conversation cost, and the pre-run estimate and cost gate (design D9)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from opencg_bench.settings import BENCH, load_yaml


@dataclass
class Usage:
    """The answering model's tokens for one conversation (all calls summed)."""

    input: int = 0  # uncached input
    cache_read: int = 0
    cache_write_5m: int = 0
    cache_write_1h: int = 0
    output: int = 0

    @property
    def total(self) -> int:
        """Every token processed: caching changes cost, not this count (D9)."""
        return (
            self.input + self.cache_read + self.cache_write_5m + self.cache_write_1h + self.output
        )

    def add(self, other: Usage) -> None:
        self.input += other.input
        self.cache_read += other.cache_read
        self.cache_write_5m += other.cache_write_5m
        self.cache_write_1h += other.cache_write_1h
        self.output += other.output

    def to_dict(self) -> dict:
        return {
            "input": self.input,
            "cache_read": self.cache_read,
            "cache_write_5m": self.cache_write_5m,
            "cache_write_1h": self.cache_write_1h,
            "output": self.output,
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> Usage:
        return cls(**{k: int(v) for k, v in (d or {}).items() if k in cls.__dataclass_fields__})


@dataclass
class Price:
    provider: str
    model: str
    input_usd_per_m: float
    output_usd_per_m: float
    cache_read_usd_per_m: float
    cache_write_usd_per_m: dict[str, float]
    tiers: list[dict] = field(default_factory=list)
    source: str = ""
    as_of: str = ""

    def _rates(self, prompt_tokens: int) -> tuple[float, float]:
        """(input, output) rates for a request of this prompt size; tiers override."""
        rate_in, rate_out = self.input_usd_per_m, self.output_usd_per_m
        for tier in sorted(self.tiers, key=lambda t: t["above_input_tokens"]):
            if prompt_tokens > tier["above_input_tokens"]:
                rate_in = tier.get("input_usd_per_m", rate_in)
                rate_out = tier.get("output_usd_per_m", rate_out)
        return rate_in, rate_out

    def cost(self, usage: Usage) -> float:
        """Cost as charged, for one request's usage."""
        prompt = usage.input + usage.cache_read + usage.cache_write_5m + usage.cache_write_1h
        rate_in, rate_out = self._rates(prompt)
        scale = rate_in / self.input_usd_per_m if self.input_usd_per_m else 1.0
        return (
            usage.input * rate_in
            + usage.cache_read * self.cache_read_usd_per_m * scale
            + usage.cache_write_5m * self.cache_write_usd_per_m.get("5m", rate_in) * scale
            + usage.cache_write_1h * self.cache_write_usd_per_m.get("1h", rate_in) * scale
            + usage.output * rate_out
        ) / 1_000_000

    def list_cost(self, usage: Usage) -> float:
        """Uncached list-price cost: every input token at the input rate (D9)."""
        prompt = usage.input + usage.cache_read + usage.cache_write_5m + usage.cache_write_1h
        rate_in, rate_out = self._rates(prompt)
        return (prompt * rate_in + usage.output * rate_out) / 1_000_000


def load_prices(path: Path | None = None) -> dict[str, Price]:
    rows = load_yaml(path or BENCH / "prices.yaml")
    out: dict[str, Price] = {}
    for raw in rows:
        price = Price(**{k: v for k, v in raw.items() if k != "footnote"})
        out[price.model] = price
    return out


# --- estimate and gate --------------------------------------------------------------


class CostGateError(RuntimeError):
    pass


@dataclass
class Estimate:
    conversations: int
    usd: float
    hours: float
    by_arm: dict[str, dict]


def estimate(
    counts: dict[tuple[str, str], int],
    planning: dict,
    prices: dict[str, Price],
    model_ids: dict[str, str],
    concurrency: int,
) -> Estimate:
    """Cost and time for `counts[(model_key, arm)]` conversations, from planning values."""
    total_usd, total_seconds, total_n = 0.0, 0.0, 0
    by_arm: dict[str, dict] = {}
    for (model_key, arm), n in sorted(counts.items()):
        tok = planning["tokens_per_conversation"][arm]
        cached = float(tok.get("cached_fraction", 0.0))
        per = Usage(
            input=int(tok["input"] * (1 - cached)),
            cache_read=int(tok["input"] * cached),
            output=int(tok["output"]),
        )
        price = prices.get(model_ids[model_key])
        if price is None:  # an unpriced model would slip under the cost gate at $0
            raise CostGateError(f"{model_ids[model_key]} has no price in bench/prices.yaml")
        usd = price.cost(per) * n
        seconds = planning["seconds_per_conversation"][arm] * n
        total_usd += usd
        total_seconds += seconds
        total_n += n
        row = by_arm.setdefault(arm, {"conversations": 0, "usd": 0.0})
        row["conversations"] += n
        row["usd"] += usd
    return Estimate(total_n, total_usd, total_seconds / 3600 / max(1, concurrency), by_arm)


def check_cost_gate(est: Estimate, max_usd: float, confirmed: bool | None = None) -> None:
    """Refuse to start above `max_usd` unless BENCH_CONFIRM=1 (D9)."""
    if confirmed is None:
        confirmed = os.environ.get("BENCH_CONFIRM") == "1"
    if est.usd > max_usd and not confirmed:
        raise CostGateError(
            f"estimated cost US${est.usd:,.2f} for {est.conversations:,} conversations exceeds "
            f"BENCH_MAX_USD={max_usd:,.2f}; set BENCH_CONFIRM=1 to run it"
        )
