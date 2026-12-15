"""DexScreener: discovery (profiles, boosts) and market data. Free API, no key."""
from __future__ import annotations

import logging
from typing import Optional

from .http import Http
from .models import Market

log = logging.getLogger("dexscreener")

BASE = "https://api.dexscreener.com"
PREFERRED_QUOTES = {"SOL", "WSOL", "USDC", "USDT"}


def _f(x, default: float = 0.0) -> float:
    try:
        return float(x) if x is not None else default
    except (TypeError, ValueError):
        return default


def _i(x, default: int = 0) -> int:
    try:
        return int(x) if x is not None else default
    except (TypeError, ValueError):
        return default


def parse_pair(p: dict) -> Optional[Market]:
    """Convert one DexScreener pair object to a Market (None if unusable)."""
    if not isinstance(p, dict) or p.get("chainId") != "solana":
        return None
    base = p.get("baseToken") or {}
    mint = base.get("address")
    if not mint:
        return None
    quote = p.get("quoteToken") or {}
    vol = p.get("volume") or {}
    tx = p.get("txns") or {}
    chg = p.get("priceChange") or {}
    liq = p.get("liquidity") or {}
    mcap = _f(p.get("marketCap"))
    from_fdv = False
    if mcap <= 0:
        mcap = _f(p.get("fdv"))
        from_fdv = mcap > 0
    socials = []
    info = p.get("info") or {}
    if info.get("websites"):
        socials.append("website")
    for s in info.get("socials") or []:
        t = (s or {}).get("type")
        if t and t not in socials:
            socials.append(t)

    def tx_(win, side):
        return _i((tx.get(win) or {}).get(side))

    return Market(
        mint=mint,
        symbol=base.get("symbol") or "",
        name=base.get("name") or "",
        pair_address=p.get("pairAddress") or "",
        dex_id=(p.get("dexId") or "").lower(),
        quote_symbol=(quote.get("symbol") or "").upper(),
        price_usd=_f(p.get("priceUsd")),
        mcap=mcap,
        mcap_from_fdv=from_fdv,
        liquidity_usd=_f(liq.get("usd")),
        vol_m5=_f(vol.get("m5")), vol_h1=_f(vol.get("h1")), vol_h6=_f(vol.get("h6")), vol_h24=_f(vol.get("h24")),
        buys_m5=tx_("m5", "buys"), sells_m5=tx_("m5", "sells"),
        buys_h1=tx_("h1", "buys"), sells_h1=tx_("h1", "sells"),
        buys_h6=tx_("h6", "buys"), sells_h6=tx_("h6", "sells"),
        buys_h24=tx_("h24", "buys"), sells_h24=tx_("h24", "sells"),
        chg_m5=_f(chg.get("m5")), chg_h1=_f(chg.get("h1")), chg_h6=_f(chg.get("h6")), chg_h24=_f(chg.get("h24")),
        pair_created_ms=_i(p.get("pairCreatedAt")),
        url=p.get("url") or "",
        socials=socials,
    )


def pick_best(markets: list[Market]) -> Optional[Market]:
    """Prefer SOL/USDC/USDT-quoted pairs, then the deepest liquidity."""
    if not markets:
        return None
    return max(markets, key=lambda m: (m.quote_symbol in PREFERRED_QUOTES, m.liquidity_usd))


class DexScreener:
    def __init__(self, http: Http):
        self.http = http

    async def _profile_mints(self, path: str) -> list[str]:
        data = await self.http.get_json(BASE + path, limiter="dex_profiles")
        items = data if isinstance(data, list) else (data or {}).get("data", []) if isinstance(data, dict) else []
        out = []
        for it in items:
            if isinstance(it, dict) and it.get("chainId") == "solana" and it.get("tokenAddress"):
                out.append(it["tokenAddress"])
        return out

    async def discover(self, cycle: int) -> dict[str, str]:
        """Return {mint: source}. Slow-changing lists are polled less often."""
        found: dict[str, str] = {}
        for m in await self._profile_mints("/token-profiles/latest/v1"):
            found.setdefault(m, "dex_profile")
        for m in await self._profile_mints("/token-boosts/latest/v1"):
            found.setdefault(m, "dex_boost")
        if cycle % 5 == 0:
            for m in await self._profile_mints("/token-boosts/top/v1"):
                found.setdefault(m, "dex_top_boost")
        return found

    async def get_markets(self, mints: list[str]) -> dict[str, Market]:
        """Batch-fetch market data (30 addresses per request)."""
        result: dict[str, Market] = {}
        for i in range(0, len(mints), 30):
            chunk = mints[i:i + 30]
            data = await self.http.get_json(f"{BASE}/latest/dex/tokens/{','.join(chunk)}", limiter="dex_pairs")
            pairs = (data or {}).get("pairs") if isinstance(data, dict) else data
            by_mint: dict[str, list[Market]] = {}
            for p in pairs or []:
                m = parse_pair(p)
                if m and m.mint in chunk:
                    by_mint.setdefault(m.mint, []).append(m)
            for mint, lst in by_mint.items():
                best = pick_best(lst)
                if best:
                    result[mint] = best
        return result
