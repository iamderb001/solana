"""100-point scoring, adapted for on-chain-only data.

Weights from the strategy: narrative 30, legitimacy 25, community 20,
momentum 20, liquidity 5. Narrative and community need social data that this
bot does not use, so they are reported as UNAVAILABLE (never guessed). The
remaining 50 points (legitimacy 25 + momentum 20 + liquidity 5) are scaled to
a 0-100 total so the strategy's 70 / 55 tiers stay meaningful.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .config import Config
from .models import Market, Security

LEGIT_MAX, MOM_MAX, LIQ_MAX = 25.0, 20.0, 5.0
AVAILABLE_MAX = LEGIT_MAX + MOM_MAX + LIQ_MAX  # 50


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _ratio(buys: int, sells: int) -> Optional[float]:
    t = buys + sells
    return buys / t if t > 0 else None


@dataclass
class Metrics:
    age_min: Optional[float]
    accel5: Optional[float]   # last-5m volume pace vs the 1h average pace
    accel1: Optional[float]   # last-1h volume vs the 6h average hourly pace
    m5_buy: Optional[float]
    h1_buy: Optional[float]
    h6_buy: Optional[float]
    m5_txns: int
    h1_txns: int
    h6_txns: int


def compute_metrics(m: Market) -> Metrics:
    age = m.age_minutes
    h1_window = _clamp(age if age is not None else 60.0, 10.0, 60.0)  # minutes covered by the 1h stat
    rate5 = m.vol_h1 / (h1_window / 5.0) if m.vol_h1 > 0 else 0.0
    accel5 = m.vol_m5 / rate5 if rate5 > 0 else None
    h6_hours = _clamp((age if age is not None else 360.0) / 60.0, 1.0, 6.0)
    rate1 = m.vol_h6 / h6_hours if m.vol_h6 > 0 else 0.0
    accel1 = m.vol_h1 / rate1 if rate1 > 0 else None
    return Metrics(age, accel5, accel1,
                   _ratio(m.buys_m5, m.sells_m5), _ratio(m.buys_h1, m.sells_h1), _ratio(m.buys_h6, m.sells_h6),
                   m.txns_m5, m.txns_h1, m.txns_h6)


def is_retracement(m: Market, x: Metrics) -> bool:
    """Pullback / flash dump with returning buyers (strategy's alternative entry)."""
    return (-40.0 <= m.chg_h1 <= -10.0 and m.chg_h6 > 0 and m.chg_m5 > 0
            and x.m5_buy is not None and x.m5_buy >= 0.58 and x.m5_txns >= 5)


@dataclass
class ScoreResult:
    legitimacy: float = 0.0
    momentum: float = 0.0
    liquidity: float = 0.0
    raw: float = 0.0
    total: float = 0.0
    reasons: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def momentum_points(m: Market, x: Metrics, cfg: Config) -> tuple[float, list, list]:
    pts, why, warn = 0.0, [], []

    # Volume acceleration (max 8)
    a5, a1 = x.accel5, x.accel1
    p = 0.0
    if a5 is not None:
        p += 4 if a5 >= 3 else 3 if a5 >= 2 else 2 if a5 >= 1.3 else 1 if a5 >= 1.0 else 0
    if a1 is not None:
        p += 4 if a1 >= 2 else 3 if a1 >= 1.5 else 2 if a1 >= 1.1 else 1 if a1 >= 0.8 else 0
    pts += p
    if a5 is not None and a5 >= 1.3:
        why.append(f"Volume accelerating: last-5m pace is {a5:.1f}x the 1h average")
    elif a5 is not None and a5 < 0.7:
        warn.append(f"Volume fading: last-5m pace only {a5:.1f}x the 1h average")
    if a1 is not None and a1 >= 1.5:
        why.append(f"1h volume is {a1:.1f}x the hourly average of the last 6h")

    # Buy pressure (max 6)
    if x.h1_buy is not None:
        blend = x.h1_buy if x.m5_buy is None or x.m5_txns < 5 else 0.6 * x.h1_buy + 0.4 * x.m5_buy
        bp = 6 if blend >= 0.65 else 5 if blend >= 0.58 else 3 if blend >= 0.52 else 1 if blend >= 0.48 else 0
        if x.h1_txns < 30:
            bp = min(bp, 2)
            warn.append(f"Low activity: only {x.h1_txns} transactions in the last hour")
        pts += bp
        if bp >= 5:
            why.append(f"Strong buy pressure: {x.h1_buy:.0%} buys over {x.h1_txns} txns in 1h")
        elif blend < 0.48:
            warn.append(f"Sell pressure: only {x.h1_buy:.0%} of 1h transactions are buys")

    # Price action (max 4): early expansion is good, extended moves are not
    c = m.chg_h1
    if c >= 0:
        pa = 4 if 5 <= c <= 60 else 2 if c < 5 or c <= cfg.scalp_max_h1_change else 0
        if c > cfg.scalp_max_h1_change:
            warn.append(f"Extended move: +{c:.0f}% in 1h (late-entry risk)")
        elif 5 <= c <= 60:
            why.append(f"Early expansion: +{c:.0f}% in 1h")
    elif is_retracement(m, x):
        pa = 3
        why.append(f"Retracement ({c:.0f}% 1h) with buyers returning")
    else:
        pa = 0
        if c <= -25:
            warn.append(f"Price down {c:.0f}% in 1h")
    pts += pa

    # Participation (max 2)
    pts += 2 if x.h1_txns >= 200 else 1 if x.h1_txns >= 80 else 0
    return _clamp(pts, 0, MOM_MAX), why, warn


def liquidity_points(m: Market, cfg: Config) -> float:
    liq = m.liquidity_usd
    if liq >= 50_000:
        return 5
    if liq >= 25_000:
        return 4
    if liq >= 15_000:
        return 3
    if liq >= 8_000:
        return 2
    return 1 if liq >= cfg.min_liquidity else 0


def legitimacy_points(m: Market, s: Security, cfg: Config) -> tuple[float, list, list]:
    pts, why, warn = 0.0, [], []

    def rel(value: float, limit: float, tiers: tuple[float, float, float], pts_: tuple[float, float, float]) -> float:
        for frac, p in zip(tiers, pts_):
            if value <= limit * frac:
                return p
        return 0.0

    # Developer holding (5)
    if s.dev_pct is None:
        warn.append("Developer holding unavailable")
    else:
        pts += rel(s.dev_pct, cfg.max_dev_pct, (0.2, 0.5, 1.0), (5, 4, 2))
        if s.dev_pct <= cfg.max_dev_pct * 0.2:
            why.append(f"Dev holds {s.dev_pct:.1f}%")
    # Largest single holder (5)
    if s.top_holder_pct is not None:
        pts += rel(s.top_holder_pct, cfg.max_single_holder_pct, (1 / 3, 2 / 3, 1.0), (5, 4, 3))
    # Top-10 concentration (5)
    if s.top10_pct is not None:
        t = s.top10_pct
        pts += 5 if t <= 15 else 4 if t <= 25 else 2 if t <= 35 else 1 if t <= 50 else 0
        if t <= 25:
            why.append(f"Well distributed: top-10 holders own {t:.0f}%")
        elif t > 35:
            warn.append(f"Concentrated: top-10 holders own {t:.0f}%")
    # Bundled / insider supply (5)
    if s.insider_pct is not None:
        pts += rel(s.insider_pct, cfg.max_bundle_pct, (0.125, 0.375, 0.625), (5, 4, 3)) or (
            1 if s.insider_pct <= cfg.max_bundle_pct else 0)
        if s.insider_pct >= cfg.max_bundle_pct * 0.5:
            warn.append(f"Insider/bundled supply {s.insider_pct:.0f}%")
    # Extras (5): holder count, clean risk flags, liquidity locked
    if s.total_holders is not None:
        pts += 2 if s.total_holders >= 500 else 1 if s.total_holders >= 150 else 0
    if not s.danger_risks:
        pts += 2
    else:
        warn.append("RugCheck danger flags: " + ", ".join(s.danger_risks[:3]))
    if m.dex_id in cfg.lp_exempt_dexes or (s.lp_locked_pct or 0) >= 95:
        pts += 1
    return _clamp(pts, 0, LEGIT_MAX), why, warn


def score_token(m: Market, s: Security, cfg: Config) -> tuple[ScoreResult, Metrics]:
    x = compute_metrics(m)
    leg, leg_why, leg_warn = legitimacy_points(m, s, cfg)
    mom, mom_why, mom_warn = momentum_points(m, x, cfg)
    liq = liquidity_points(m, cfg)
    raw = leg + mom + liq
    r = ScoreResult(legitimacy=leg, momentum=mom, liquidity=liq, raw=raw,
                    total=round(raw / AVAILABLE_MAX * 100), reasons=mom_why + leg_why, warnings=mom_warn + leg_warn)
    if m.mcap_from_fdv:
        r.warnings.append("Market cap is FDV (circulating-supply market cap not reported)")
    if not m.socials:
        r.warnings.append("No website/socials listed on DexScreener")
    return r, x
