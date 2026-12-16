import asyncio
import time

import pytest

from bot.formatter import format_alert
from bot.scanner import Scanner
from bot.storage import Storage
from bot.summary import build_summary
from bot.tracker import Tracker
from bot.engine import evaluate
from conftest import make_market, make_runner_market, make_sec


class FakeDex:
    def __init__(self):
        self.found = {}
        self.markets = {}

    async def discover(self, cycle):
        return dict(self.found)

    async def get_markets(self, mints):
        return {m: self.markets[m] for m in mints if m in self.markets}


class FakeRug:
    def __init__(self):
        self.sec = {}

    async def get_security(self, market):
        return self.sec.get(market.mint)


class FakeTelegram:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(text)
        return True


@pytest.fixture
def env(cfg):
    st = Storage(cfg.data_dir)
    dex, rug, tg = FakeDex(), FakeRug(), FakeTelegram()
    clock = {"t": time.time()}
    sc = Scanner(cfg, st, dex, None, rug, tg, now_fn=lambda: clock["t"])
    return cfg, st, dex, rug, tg, sc, clock


def run(coro):
    return asyncio.run(coro)


def test_alert_sent_once_with_contract_address(env):
    cfg, st, dex, rug, tg, sc, clock = env
    m = make_market()
    dex.found = {m.mint: "dex_profile"}
    dex.markets = {m.mint: m}
    rug.sec = {m.mint: make_sec()}
    run(sc.run_cycle())
    assert len(tg.sent) == 1
    assert f"<code>{m.mint}</code>" in tg.sent[0] and "TRADE ALERT" in tg.sent[0] and "SCALP" in tg.sent[0]
    # next cycle after the recheck interval: no duplicate
    clock["t"] += 120
    run(sc.run_cycle())
    assert len(tg.sent) == 1


def test_bot_alert_is_recorded_as_first_scan(env):
    cfg, st, dex, rug, tg, sc, clock = env
    cfg.telegram_chat_ids = ["-1001"]
    m = make_market()
    dex.found, dex.markets = {m.mint: "x"}, {m.mint: m}
    rug.sec = {m.mint: make_sec()}
    run(sc.run_cycle())
    row = st.get_scan("-1001", m.mint)
    assert row is not None and row["is_bot"] == 1 and row["mcap"] == m.mcap


def test_blocked_token_never_alerts(env):
    cfg, st, dex, rug, tg, sc, clock = env
    m = make_market()
    dex.found, dex.markets = {m.mint: "x"}, {m.mint: m}
    rug.sec = {m.mint: make_sec(mint_authority_active=True)}
    run(sc.run_cycle())
    assert tg.sent == []
    assert st.stats_for_day(__import__("bot.storage", fromlist=["utc_day"]).utc_day()).get("block:mint_authority") == 1


def test_missing_security_data_does_not_alert_and_retries(env):
    cfg, st, dex, rug, tg, sc, clock = env
    m = make_market()
    dex.found, dex.markets = {m.mint: "x"}, {m.mint: m}
    run(sc.run_cycle())
    assert tg.sent == []
    row = st.db.execute("SELECT * FROM tokens WHERE mint=?", (m.mint,)).fetchone()
    assert row["status"] == "active" and row["strikes"] == 1
    # RugCheck data arrives later -> alert
    rug.sec = {m.mint: make_sec()}
    clock["t"] += cfg.security_retry_seconds + 1
    run(sc.run_cycle())
    assert len(tg.sent) == 1


def test_hourly_cap_defers_and_prioritizes_trade_alerts(env):
    cfg, st, dex, rug, tg, sc, clock = env
    cfg.max_alerts_per_hour = 2
    ms = []
    for i in range(4):
        m = make_market(mint=f"MINT{i}" + "1" * 36, symbol=f"T{i}")
        ms.append(m)
        dex.found[m.mint] = "x"
        dex.markets[m.mint] = m
        rug.sec[m.mint] = make_sec()
    run(sc.run_cycle())
    assert len(tg.sent) == 2
    # an hour later the deferred ones go out
    clock["t"] += 3700
    run(sc.run_cycle())
    assert len(tg.sent) == 4


def test_realert_on_score_jump_only(env):
    cfg, st, dex, rug, tg, sc, clock = env
    # first alert as a modest score
    m = make_market(vol_m5=2000, buys_m5=12, sells_m5=8)
    dex.found, dex.markets = {m.mint: "x"}, {m.mint: m}
    rug.sec = {m.mint: make_sec(top10_pct=30.0, insider_pct=15.0, total_holders=100)}
    run(sc.run_cycle())
    first = st.last_alert(m.mint)
    assert first is not None and len(tg.sent) == 1
    # improves a lot -> update alert
    clock["t"] += 120
    rug.sec = {m.mint: make_sec()}
    dex.markets[m.mint] = make_market(mint=m.mint, vol_m5=3500, buys_m5=20, sells_m5=5, liquidity_usd=60_000)
    run(sc.run_cycle())
    last = st.last_alert(m.mint)
    assert last["score"] >= first["score"] + cfg.realert_score_jump
    assert len(tg.sent) == 2 and "UPDATE" in tg.sent[1] and last["is_realert"] == 1
    # same data again: no further update
    clock["t"] += 120
    run(sc.run_cycle())
    assert len(tg.sent) == 2


def test_watchlist_then_upgrade_to_trade_alert(env):
    cfg, st, dex, rug, tg, sc, clock = env
    m = make_market(buys_m5=2, sells_m5=1)  # high score but no confirmed setup -> watchlist
    dex.found, dex.markets = {m.mint: "x"}, {m.mint: m}
    rug.sec = {m.mint: make_sec()}
    run(sc.run_cycle())
    assert len(tg.sent) == 1 and "WATCHLIST" in tg.sent[0]
    clock["t"] += 120
    dex.markets[m.mint] = make_market(mint=m.mint)  # scalp setup now confirmed
    run(sc.run_cycle())
    assert len(tg.sent) == 2 and "TRADE ALERT" in tg.sent[1] and "UPDATE" in tg.sent[1]


def test_tracker_records_checkpoints_and_summary(env):
    cfg, st, dex, rug, tg, sc, clock = env
    m = make_market()
    dex.found, dex.markets = {m.mint: "x"}, {m.mint: m}
    rug.sec = {m.mint: make_sec()}
    run(sc.run_cycle())
    aid = st.last_alert(m.mint)["id"]
    t0 = st.last_alert(m.mint)["ts"]
    tr = Tracker(cfg, st, dex)
    # price doubles after 5 minutes
    dex.markets[m.mint] = make_market(mint=m.mint, price_usd=m.price_usd * 2)
    run(tr.run_once(now=t0 + 5 * 60 + 5))
    # price halves at 1h
    dex.markets[m.mint] = make_market(mint=m.mint, price_usd=m.price_usd * 0.5)
    run(tr.run_once(now=t0 + 60 * 60 + 5))
    cps = {r["minutes"]: r["return_pct"] for r in st.db.execute("SELECT * FROM checkpoints WHERE alert_id=?", (aid,))}
    assert round(cps[5]) == 100 and round(cps[60]) == -50
    a = st.last_alert(m.mint)
    assert a["peak_price"] == pytest.approx(m.price_usd * 2) and a["min_price"] == pytest.approx(m.price_usd * 0.5)
    # missed windows are recorded as unavailable and the alert is closed after 24h
    dex.markets = {}
    run(tr.run_once(now=t0 + 25 * 3600))
    assert st.last_alert(m.mint)["done"] == 1
    text = build_summary(cfg, st, now=t0 + 25 * 3600 - 1000)
    assert "Daily summary" in text and "5m" in text and "Win" in text


def test_format_alert_contains_key_fields(cfg):
    m = make_runner_market()
    d = evaluate(m, make_sec(), cfg)
    txt = format_alert(d)
    for needle in (m.mint, "Contract address", "Score", "Narrative: N/A", "RugCheck", "Alert only"):
        assert needle in txt
