from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Market:
    """Market snapshot of a token's best Solana pair (from DexScreener)."""
    mint: str
    symbol: str = ""
    name: str = ""
    pair_address: str = ""
    dex_id: str = ""
    quote_symbol: str = ""
    price_usd: float = 0.0
    mcap: float = 0.0
    mcap_from_fdv: bool = False
    liquidity_usd: float = 0.0
    vol_m5: float = 0.0
    vol_h1: float = 0.0
    vol_h6: float = 0.0
    vol_h24: float = 0.0
    buys_m5: int = 0
    sells_m5: int = 0
    buys_h1: int = 0
    sells_h1: int = 0
    buys_h6: int = 0
    sells_h6: int = 0
    buys_h24: int = 0
    sells_h24: int = 0
    chg_m5: float = 0.0
    chg_h1: float = 0.0
    chg_h6: float = 0.0
    chg_h24: float = 0.0
    pair_created_ms: int = 0
    url: str = ""
    socials: list = field(default_factory=list)  # informational only, never scored

    @property
    def age_minutes(self) -> Optional[float]:
        if not self.pair_created_ms:
            return None
        return max(0.0, (time.time() * 1000 - self.pair_created_ms) / 60000.0)

    @property
    def txns_m5(self) -> int:
        return self.buys_m5 + self.sells_m5

    @property
    def txns_h1(self) -> int:
        return self.buys_h1 + self.sells_h1

    @property
    def txns_h6(self) -> int:
        return self.buys_h6 + self.sells_h6


@dataclass
class Security:
    """Holder / contract safety data (from RugCheck). None = unavailable."""
    available: bool = True
    rugged: bool = False
    mint_authority_active: bool = False
    freeze_authority_active: bool = False
    dev_pct: Optional[float] = None
    top_holder_pct: Optional[float] = None  # largest holder, LP / curve accounts excluded
    top10_pct: Optional[float] = None
    insider_pct: Optional[float] = None  # share held by insider / bundled wallets
    total_holders: Optional[int] = None
    lp_locked_pct: Optional[float] = None
    transfer_fee_pct: float = 0.0
    danger_risks: list = field(default_factory=list)
    warn_risks: list = field(default_factory=list)
