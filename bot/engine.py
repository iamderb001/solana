"""Combines hard blocks, scoring and strategy qualification into one decision."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .config import Config
from .models import Market, Security
from .scoring import Metrics, ScoreResult, score_token
from .security import market_filter, security_blocks
from .strategies import qualify_runner, qualify_scalp


@dataclass
class Decision:
    market: Market
    security: Optional[Security] = None
    blocked: list = field(default_factory=list)        # [(code, text)]
    score: Optional[ScoreResult] = None
    metrics: Optional[Metrics] = None
    tier: Optional[str] = None                          # "TRADE" | "WATCH" | None
    strong: bool = False
    labels: list = field(default_factory=list)          # ["SCALP", "RUNNER"]
    strategy_notes: dict = field(default_factory=dict)  # label -> why it qualified
    warnings: list = field(default_factory=list)

    @property
    def total(self) -> float:
        return self.score.total if self.score else 0.0


TIER_RANK = {None: 0, "WATCH": 1, "TRADE": 2}


def evaluate(m: Market, s: Security, cfg: Config) -> Decision:
    d = Decision(market=m, security=s)

    blocks = security_blocks(m, s, cfg)
    # In "flag" mode the market-cap range is advisory; everything else is a hard block.
    mf = market_filter(m, cfg)
    if mf and mf.code not in ("too_young",):
        blocks.append((mf.code, mf.text))
    if blocks:
        d.blocked = blocks
        return d

    sc, x = score_token(m, s, cfg)
    d.score, d.metrics = sc, x
    d.warnings = list(sc.warnings)
    if cfg.outside_range_mode == "flag" and not (cfg.min_mcap <= m.mcap <= cfg.max_mcap):
        d.warnings.insert(0, f"Outside screening range (${cfg.min_mcap:,.0f} - ${cfg.max_mcap:,.0f})")

    ok_a, why_a = qualify_scalp(m, x, cfg)
    ok_b, why_b = qualify_runner(m, s, x, sc, cfg)
    if ok_a:
        d.labels.append("SCALP")
        d.strategy_notes["SCALP"] = why_a
    if ok_b:
        d.labels.append("RUNNER")
        d.strategy_notes["RUNNER"] = why_b

    if sc.total >= cfg.trade_min_score and d.labels:
        d.tier = "TRADE"
        d.strong = sc.total >= cfg.strong_min_score
    elif sc.total >= cfg.watchlist_min_score:
        d.tier = "WATCH"
        if sc.total >= cfg.trade_min_score:
            d.warnings.append("Score qualifies for a trade alert but no strategy setup is confirmed yet")
    return d
