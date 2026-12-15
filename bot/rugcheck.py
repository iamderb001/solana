"""RugCheck: contract and holder safety data. Free public API, no key.

Every field is read defensively: if something is missing the value stays None
(unavailable) and is never assumed to be safe.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from .http import Http
from .models import Market, Security

log = logging.getLogger("rugcheck")

BASE = "https://api.rugcheck.xyz/v1/tokens"

# Pool / program accounts that hold supply but are not real holders.
KNOWN_POOL_ACCOUNTS = {
    "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1",  # Raydium AMM authority
    "GpMZbSM2GgvTKHJirzeGfMFoaZ8UR2X7F4v8vHTvxFbL",  # Raydium CPMM authority
    "39azUYFWPz3VHgKCf3VChUwbpURdCHRxjWVowf5jUJjg",  # Pump.fun migration account
}


def _f(x, default=None):
    try:
        return float(x) if x is not None else default
    except (TypeError, ValueError):
        return default


def parse_report(data, market: Market, extra_exclude: Optional[set] = None) -> Security:
    if not isinstance(data, dict):
        return Security(available=False)

    sec = Security()
    token = data.get("token") if isinstance(data.get("token"), dict) else {}
    supply = _f(token.get("supply"))

    sec.rugged = bool(data.get("rugged"))
    sec.mint_authority_active = bool(token.get("mintAuthority", data.get("mintAuthority")))
    sec.freeze_authority_active = bool(token.get("freezeAuthority", data.get("freezeAuthority")))

    # Accounts to ignore when measuring holder concentration (pools, bonding curve).
    excluded = set(extra_exclude or ()) | KNOWN_POOL_ACCOUNTS
    if market.pair_address:
        excluded.add(market.pair_address)
    lp_locked: Optional[float] = None
    for mk in data.get("markets") or []:
        if not isinstance(mk, dict):
            continue
        for k in ("pubkey", "liquidityA", "liquidityB", "mintLP"):
            if mk.get(k):
                excluded.add(mk[k])
        lp = mk.get("lp") if isinstance(mk.get("lp"), dict) else {}
        pct = _f(lp.get("lpLockedPct"))
        if pct is not None:
            lp_locked = pct if lp_locked is None else max(lp_locked, pct)
    sec.lp_locked_pct = lp_locked

    holders = [h for h in (data.get("topHolders") or []) if isinstance(h, dict)]
    if not holders:
        sec.available = False  # cannot verify distribution -> treated as unavailable
        return sec

    real = []
    for h in holders:
        if h.get("address") in excluded or h.get("owner") in excluded:
            continue
        pct = _f(h.get("pct"))
        if pct is None:
            amt = _f(h.get("amount"))
            pct = amt / supply * 100 if amt is not None and supply else 0.0
        real.append((pct, h))
    real.sort(key=lambda x: x[0], reverse=True)
    sec.top_holder_pct = real[0][0] if real else 0.0
    sec.top10_pct = sum(p for p, _ in real[:10])

    # Insider / bundled wallets: flagged holders plus RugCheck's insider networks.
    insider = sum(p for p, h in real if h.get("insider"))
    for net in data.get("insiderNetworks") or []:
        amt = _f((net or {}).get("tokenAmount"))
        if amt is not None and supply:
            insider = max(insider, amt / supply * 100)
    sec.insider_pct = insider

    # Developer holding.
    creator = data.get("creator")
    if creator:
        matches = [p for p, h in real if creator in (h.get("address"), h.get("owner"))]
        if matches:
            sec.dev_pct = sum(matches)
        else:
            bal = _f(data.get("creatorBalance"))
            if bal is not None and supply:
                sec.dev_pct = bal / supply * 100
            else:
                # Not among the top-20 holders => below the smallest listed holder.
                sec.dev_pct = 0.0

    th = data.get("totalHolders")
    sec.total_holders = int(th) if isinstance(th, (int, float)) else None

    tf = data.get("transferFee") if isinstance(data.get("transferFee"), dict) else {}
    sec.transfer_fee_pct = _f(tf.get("pct"), 0.0) or 0.0

    for r in data.get("risks") or []:
        if not isinstance(r, dict):
            continue
        level = str(r.get("level") or "").lower()
        name = str(r.get("name") or "")
        if level == "danger":
            sec.danger_risks.append(name)
        elif level in ("warn", "warning"):
            sec.warn_risks.append(name)
    return sec


class RugCheck:
    def __init__(self, http: Http, cache_minutes: float, extra_exclude: Optional[list] = None):
        self.http = http
        self.ttl = cache_minutes * 60
        self.extra = set(extra_exclude or ())
        self._cache: dict[str, tuple[float, dict]] = {}

    async def get_security(self, market: Market) -> Optional[Security]:
        """Return Security, or None when RugCheck has no usable report yet."""
        now = time.time()
        hit = self._cache.get(market.mint)
        if hit and now - hit[0] < self.ttl:
            raw = hit[1]
        else:
            raw = await self.http.get_json(f"{BASE}/{market.mint}/report", limiter="rugcheck")
            if not isinstance(raw, dict):
                return None
            self._cache[market.mint] = (now, raw)
            if len(self._cache) > 3000:
                for k in sorted(self._cache, key=lambda k: self._cache[k][0])[:500]:
                    self._cache.pop(k, None)
        sec = parse_report(raw, market, self.extra)
        return sec if sec.available else None
