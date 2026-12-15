"""Hard blocks. Any block means NO alert, whatever the score is."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .config import Config
from .models import Market, Security


@dataclass
class MarketFilter:
    code: str
    text: str
    recheck_seconds: int
    expire: bool = False


def market_filter(m: Market, cfg: Config) -> Optional[MarketFilter]:
    """Cheap checks on market data only (run before calling RugCheck)."""
    age = m.age_minutes
    if m.price_usd <= 0 or m.mcap <= 0:
        return MarketFilter("no_price_or_mcap", "no price / market cap data", 90)
    if age is not None:
        if age > cfg.max_token_age_hours * 60:
            return MarketFilter("too_old", "older than max token age", 0, expire=True)
        if age < cfg.min_token_age_minutes:
            return MarketFilter("too_young", "pair younger than minimum age", 60)
    if cfg.outside_range_mode == "block":
        if m.mcap < cfg.min_mcap:
            expire = age is not None and age > cfg.prune_low_mcap_after_hours * 60
            return MarketFilter("mcap_below_min", f"market cap below ${cfg.min_mcap:,.0f}", 90, expire)
        if m.mcap > cfg.max_mcap:
            return MarketFilter("mcap_above_max", f"market cap above ${cfg.max_mcap:,.0f}", 600)
    if m.liquidity_usd < cfg.min_liquidity:
        return MarketFilter("low_liquidity", f"liquidity below ${cfg.min_liquidity:,.0f}", 90)
    if m.liquidity_usd / m.mcap < cfg.min_liq_mcap_ratio:
        return MarketFilter("thin_exit_liquidity",
                            f"liquidity under {cfg.min_liq_mcap_ratio:.0%} of market cap (poor exit liquidity)", 120)
    return None


def security_blocks(m: Market, s: Security, cfg: Config) -> list[tuple[str, str]]:
    """Return [(code, human text)] for every hard block that applies."""
    out: list[tuple[str, str]] = []
    if s.rugged:
        out.append(("rugged", "flagged as rugged"))
    if s.mint_authority_active:
        out.append(("mint_authority", "mint authority still active"))
    if s.freeze_authority_active:
        out.append(("freeze_authority", "freeze authority still active"))
    if s.dev_pct is not None and s.dev_pct > cfg.max_dev_pct:
        out.append(("dev_holding", f"developer holds {s.dev_pct:.1f}% (> {cfg.max_dev_pct:g}%)"))
    if s.top_holder_pct is not None and s.top_holder_pct > cfg.max_single_holder_pct:
        out.append(("single_holder", f"a single holder owns {s.top_holder_pct:.1f}% (> {cfg.max_single_holder_pct:g}%)"))
    if s.insider_pct is not None and s.insider_pct >= cfg.max_bundle_pct:
        out.append(("bundle", f"bundled/insider supply {s.insider_pct:.0f}% (>= {cfg.max_bundle_pct:g}%)"))
    if m.dex_id not in cfg.lp_exempt_dexes:
        if s.lp_locked_pct is None:
            out.append(("lp_unknown", "liquidity lock status unavailable"))
        elif s.lp_locked_pct < cfg.min_lp_locked_pct:
            out.append(("lp_unlocked", f"only {s.lp_locked_pct:.0f}% of LP locked/burned (< {cfg.min_lp_locked_pct:g}%)"))
    if s.transfer_fee_pct > cfg.max_transfer_fee_pct:
        out.append(("transfer_fee", f"token transfer fee {s.transfer_fee_pct:g}%"))
    for name in s.danger_risks:
        low = name.lower()
        if "rug" in low or "honeypot" in low or "blacklist" in low:
            out.append(("risk_flag", f"RugCheck danger: {name}"))
            break
    return out
