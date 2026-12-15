import time

import pytest

from bot.dexscreener import parse_pair, pick_best
from bot.engine import evaluate
from bot.rugcheck import parse_report
from bot.security import market_filter, security_blocks
from conftest import make_market, make_runner_market, make_sec


def test_healthy_scalp_is_trade_alert(cfg):
    d = evaluate(make_market(), make_sec(), cfg)
    assert not d.blocked
    assert d.tier == "TRADE"
    assert "SCALP" in d.labels
    assert 70 <= d.total <= 100


def test_runner_and_both_labels(cfg):
    d = evaluate(make_runner_market(), make_sec(), cfg)
    assert not d.blocked
    assert "RUNNER" in d.labels
    # make it also a scalp: strong 5m acceleration with buyers
    m = make_runner_market(vol_m5=5000, buys_m5=25, sells_m5=8)
    d2 = evaluate(m, make_sec(), cfg)
    assert d2.labels == ["SCALP", "RUNNER"]


@pytest.mark.parametrize("kw,code", [
    (dict(mint_authority_active=True), "mint_authority"),
    (dict(freeze_authority_active=True), "freeze_authority"),
    (dict(rugged=True), "rugged"),
    (dict(dev_pct=10.5), "dev_holding"),
    (dict(top_holder_pct=3.2), "single_holder"),
    (dict(insider_pct=40.0), "bundle"),
    (dict(lp_locked_pct=10.0), "lp_unlocked"),
    (dict(lp_locked_pct=None), "lp_unknown"),
    (dict(transfer_fee_pct=10.0), "transfer_fee"),
    (dict(danger_risks=["Creator history of rugged tokens"]), "risk_flag"),
])
def test_hard_blocks_override_score(cfg, kw, code):
    d = evaluate(make_market(), make_sec(**kw), cfg)
    assert code in [c for c, _ in d.blocked]
    assert d.tier is None


def test_blocks_boundaries_are_inclusive_of_limit(cfg):
    # exactly at the limits is allowed (dev 10%, holder 3%), bundle >= 40 is blocked
    assert not security_blocks(make_market(), make_sec(dev_pct=10.0, top_holder_pct=3.0, insider_pct=39.9), cfg)


def test_pumpfun_curve_is_lp_exempt(cfg):
    m = make_market(dex_id="pumpfun")
    assert not security_blocks(m, make_sec(lp_locked_pct=None), cfg)


def test_market_filters(cfg):
    assert market_filter(make_market(mcap=9_000, liquidity_usd=9_000), cfg).code == "mcap_below_min"
    assert market_filter(make_market(mcap=2_500_000), cfg).code == "mcap_above_max"
    assert market_filter(make_market(liquidity_usd=2_000), cfg).code == "low_liquidity"
    assert market_filter(make_market(mcap=1_000_000, liquidity_usd=20_000), cfg).code == "thin_exit_liquidity"
    assert market_filter(make_market(pair_created_ms=int((time.time() - 2 * 60) * 1000)), cfg).code == "too_young"
    assert market_filter(make_market(), cfg) is None


def test_flag_mode_allows_out_of_range_with_warning(cfg):
    cfg.outside_range_mode = "flag"
    d = evaluate(make_market(mcap=5_000_000, liquidity_usd=400_000), make_sec(), cfg)
    assert not d.blocked
    assert any("Outside screening range" in w for w in d.warnings)


def test_weak_security_data_lowers_score_but_not_above_100(cfg):
    d = evaluate(make_market(), make_sec(dev_pct=None), cfg)
    assert d.total <= 100
    assert any("Developer holding unavailable" in w for w in d.warnings)


def test_extended_pump_is_not_scalp(cfg):
    d = evaluate(make_market(chg_h1=400.0, chg_h6=400.0), make_sec(), cfg)
    assert "SCALP" not in d.labels


def test_retracement_scalp(cfg):
    m = make_market(chg_h1=-20.0, chg_h6=15.0, chg_m5=3.0, vol_m5=1400)
    d = evaluate(m, make_sec(), cfg)
    assert "SCALP" in d.labels


def test_high_score_without_setup_is_demoted_to_watchlist(cfg):
    # healthy distribution and a high score, but 5m activity is too thin to confirm a scalp setup
    d = evaluate(make_market(buys_m5=2, sells_m5=1), make_sec(), cfg)
    assert d.total >= cfg.trade_min_score
    assert d.labels == [] and d.tier == "WATCH"
    assert any("no strategy setup" in w for w in d.warnings)


def test_weak_momentum_lands_on_watchlist_band(cfg):
    d = evaluate(make_market(vol_m5=300, buys_m5=3, sells_m5=5, chg_h1=-5, buys_h1=60, sells_h1=70), make_sec(), cfg)
    assert cfg.watchlist_min_score <= d.total < cfg.trade_min_score and d.tier == "WATCH"


def test_below_55_gives_no_alert(cfg):
    d = evaluate(make_market(vol_m5=0, vol_h1=1000, buys_m5=0, sells_m5=1, buys_h1=20, sells_h1=40,
                             chg_h1=-30, chg_h6=-30, liquidity_usd=6000),
                 make_sec(dev_pct=9.0, top_holder_pct=3.0, top10_pct=55.0, insider_pct=30.0, total_holders=40,
                          danger_risks=["Low amount of LP Providers"]), cfg)
    assert d.total < cfg.watchlist_min_score and d.tier is None


# ------------------------------------------------------------------ parsers
def test_parse_pair_and_best_pair():
    pair = {
        "chainId": "solana", "dexId": "pumpswap", "pairAddress": "PAIR1", "url": "https://dexscreener.com/solana/PAIR1",
        "baseToken": {"address": "MINT1", "name": "Coin", "symbol": "CN"}, "quoteToken": {"symbol": "SOL"},
        "priceUsd": "0.000123", "marketCap": 55000, "fdv": 60000, "pairCreatedAt": 1_700_000_000_000,
        "liquidity": {"usd": 12000}, "volume": {"m5": 100, "h1": 1000, "h6": 3000, "h24": 9000},
        "txns": {"m5": {"buys": 3, "sells": 1}, "h1": {"buys": 40, "sells": 20}},
        "priceChange": {"m5": 1.5, "h1": 12, "h6": 30, "h24": 80},
        "info": {"websites": [{"url": "x"}], "socials": [{"type": "twitter", "url": "x"}]},
    }
    m = parse_pair(pair)
    assert m.mint == "MINT1" and m.mcap == 55000 and not m.mcap_from_fdv
    assert m.buys_h1 == 40 and m.chg_h1 == 12 and m.socials == ["website", "twitter"]
    pair2 = dict(pair, pairAddress="PAIR2", marketCap=None, liquidity={"usd": 90000})
    m2 = parse_pair(pair2)
    assert m2.mcap_from_fdv and pick_best([m, m2]).pair_address == "PAIR2"
    assert parse_pair(dict(pair, chainId="ethereum")) is None


def test_parse_report_excludes_pool_accounts_and_finds_dev():
    market = make_market(pair_address="POOLPDA")
    report = {
        "rugged": False,
        "token": {"supply": 1_000_000_000_000, "mintAuthority": None, "freezeAuthority": None},
        "creator": "DEV1", "creatorBalance": 20_000_000_000,
        "totalHolders": 321,
        "markets": [{"pubkey": "MKT", "liquidityA": "LA", "liquidityB": "LB", "lp": {"lpLockedPct": 100}}],
        "topHolders": [
            {"address": "x1", "owner": "POOLPDA", "pct": 40.0},                 # bonding curve / pool: ignored
            {"address": "x2", "owner": "LB", "pct": 12.0},                      # pool vault: ignored
            {"address": "x3", "owner": "DEV1", "pct": 2.0},
            {"address": "x4", "owner": "w4", "pct": 1.5, "insider": True},
            {"address": "x5", "owner": "w5", "pct": 1.0},
        ],
        "risks": [{"name": "Low Liquidity", "level": "warn"}],
        "transferFee": {"pct": 0},
    }
    s = parse_report(report, market)
    assert s.available and not s.mint_authority_active and not s.freeze_authority_active
    assert s.top_holder_pct == 2.0 and s.dev_pct == 2.0 and s.insider_pct == 1.5
    assert abs(s.top10_pct - 4.5) < 1e-9 and s.lp_locked_pct == 100 and s.total_holders == 321
    assert s.warn_risks == ["Low Liquidity"] and not s.danger_risks


def test_parse_report_without_holders_is_unavailable():
    assert parse_report({"topHolders": []}, make_market()).available is False
    assert parse_report(None, make_market()).available is False
