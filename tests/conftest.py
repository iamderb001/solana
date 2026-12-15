import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.config import Config  # noqa: E402
from bot.models import Market, Security  # noqa: E402


def make_market(mint="MintAAAA1111111111111111111111111111111111", **kw) -> Market:
    """A momentum (scalp-style) market, ~45 minutes old."""
    base = dict(
        mint=mint, symbol="TEST", name="Test Coin", pair_address="PairAAA", dex_id="raydium", quote_symbol="SOL",
        price_usd=0.0002, mcap=200_000, liquidity_usd=30_000,
        vol_m5=3000, vol_h1=12000, vol_h6=12000, vol_h24=12000,
        buys_m5=14, sells_m5=6, buys_h1=150, sells_h1=70, buys_h6=150, sells_h6=70, buys_h24=150, sells_h24=70,
        chg_m5=4.0, chg_h1=30.0, chg_h6=30.0, chg_h24=30.0,
        pair_created_ms=int((time.time() - 45 * 60) * 1000), url="https://dexscreener.com/solana/PairAAA",
        socials=["website", "twitter"],
    )
    base.update(kw)
    return Market(**base)


def make_runner_market(mint="MintRUN1111111111111111111111111111111111", **kw) -> Market:
    base = dict(
        mint=mint, symbol="RUN", name="Runner Coin", price_usd=0.01, mcap=800_000, liquidity_usd=90_000,
        vol_m5=1800, vol_h1=20000, vol_h6=90000, vol_h24=200000,
        buys_m5=20, sells_m5=14, buys_h1=260, sells_h1=200, buys_h6=900, sells_h6=800, buys_h24=2000, sells_h24=1800,
        chg_m5=1.0, chg_h1=6.0, chg_h6=40.0, chg_h24=90.0,
        pair_created_ms=int((time.time() - 300 * 60) * 1000),
    )
    base.update(kw)
    return make_market(**base)


def make_sec(**kw) -> Security:
    base = dict(dev_pct=1.0, top_holder_pct=1.5, top10_pct=18.0, insider_pct=4.0, total_holders=800,
                lp_locked_pct=100.0)
    base.update(kw)
    return Security(**base)


@pytest.fixture
def cfg(tmp_path):
    c = Config()
    c.data_dir = str(tmp_path)
    c.dry_run = True
    return c
