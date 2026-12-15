"""Strategy qualification. Each strategy is evaluated independently."""
from __future__ import annotations

from .config import Config
from .models import Market, Security
from .scoring import LEGIT_MAX, Metrics, ScoreResult, is_retracement


def qualify_scalp(m: Market, x: Metrics, cfg: Config) -> tuple[bool, str]:
    """Strategy A - rapid momentum scalp: rising organic volume + active buyers, not extended."""
    if x.m5_txns < cfg.scalp_min_m5_txns or x.m5_buy is None:
        return False, "not enough 5m activity"
    momentum = (x.accel5 is not None and x.accel5 >= cfg.scalp_min_accel
                and x.m5_buy >= cfg.scalp_min_m5_buy_ratio
                and m.chg_h1 <= cfg.scalp_max_h1_change)
    if momentum:
        return True, f"5m volume {x.accel5:.1f}x pace, {x.m5_buy:.0%} buys, +{m.chg_h1:.0f}% 1h (not extended)"
    if is_retracement(m, x) and x.accel5 is not None and x.accel5 >= 1.0:
        return True, f"retracement entry: {m.chg_h1:.0f}% 1h pullback, buyers returning"
    return False, "no momentum setup"


def qualify_runner(m: Market, s: Security, x: Metrics, sc: ScoreResult, cfg: Config) -> tuple[bool, str]:
    """Strategy B - runner: sustained participation and clean distribution.

    Narrative cannot be measured from on-chain data, so this is an on-chain
    proxy: it finds coins with durable activity, not coins with a good story.
    """
    age = x.age_min
    if age is None or age < cfg.runner_min_age_minutes:
        return False, "too young to judge sustained interest"
    if s.total_holders is None or s.total_holders < cfg.runner_min_holders:
        return False, "holder count too low or unavailable"
    if x.h6_txns < cfg.runner_min_h6_txns:
        return False, "not enough 6h activity"
    if x.h1_buy is None or x.h1_buy < 0.52:
        return False, "buyers not in control"
    if sc.legitimacy < cfg.runner_min_legit_fraction * LEGIT_MAX:
        return False, "legitimacy score below runner requirement"
    if s.top10_pct is None or s.top10_pct > cfg.runner_max_top10_pct:
        return False, "top-10 concentration too high"
    if m.chg_h6 <= 0 or m.chg_h1 <= -20:
        return False, "trend not intact"
    if x.accel1 is None or x.accel1 < 0.8:
        return False, "attention fading"
    return True, f"{s.total_holders} holders, {x.h6_txns} txns/6h, top-10 {s.top10_pct:.0f}%, trend intact"
