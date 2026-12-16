import asyncio
import io
import time

import pytest
from PIL import Image

from bot.commands import CommandBot, HELP_TEXT
from bot.groupstats import hitrate_text, leaderboard_text, parse_args
from bot.pnlcard import CardData, render_card
from bot.scanmonitor import ScanMonitor
from bot.scans import ScanService, extract_cas, is_pubkey
from bot.storage import Storage
from conftest import make_market, make_sec

MINT_A = "9BB6NFEcjBCtnNLFko2FqVQBq8HHM13kCyYcdQbgpump"
MINT_B = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
MINT_C = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"
CHAT = "-1001"


def run(c):
    return asyncio.run(c)


class FakeDex:
    def __init__(self):
        self.markets = {}

    async def get_markets(self, mints):
        return {m: self.markets[m] for m in mints if m in self.markets}


class FakeRug:
    def __init__(self):
        self.sec = {}

    async def get_security(self, market):
        return self.sec.get(market.mint)


class FakeTG:
    bot_username = "MyAlertBot"
    handle = "@MyAlertBot"

    def __init__(self):
        self.texts, self.photos = [], []

    async def send_to(self, chat_id, text, reply_to=None):
        self.texts.append((str(chat_id), text))
        return True

    async def send_photo(self, chat_id, png, caption, reply_to=None):
        self.photos.append((str(chat_id), png, caption))
        return True


@pytest.fixture
def env(cfg):
    cfg.telegram_chat_ids = [CHAT]
    cfg.admin_user_ids = ["99"]
    cfg.scan_user_cooldown = 0
    st = Storage(cfg.data_dir)
    st.upsert_chat(CHAT, "Meme Coins", "supergroup")
    dex, rug, tg = FakeDex(), FakeRug(), FakeTG()
    clock = {"t": time.time()}
    svc = ScanService(cfg, st, dex, rug, now_fn=lambda: clock["t"])
    bot = CommandBot(cfg, st, tg, dex, svc, lambda: "@MyAlertBot", now_fn=lambda: clock["t"])
    for mint in (MINT_A, MINT_B, MINT_C):
        dex.markets[mint] = make_market(mint=mint, symbol=mint[:3].upper(), mcap=100_000, liquidity_usd=30_000)
        rug.sec[mint] = make_sec()
    return cfg, st, dex, rug, tg, bot, svc, clock


def upd(text, user_id=1, username="alice", chat_id=CHAT, mid=1, ctype="supergroup", is_bot=False, reply_text=None):
    msg = {"message_id": mid, "text": text, "chat": {"id": int(chat_id), "type": ctype, "title": "Meme Coins"},
           "from": {"id": user_id, "username": username, "first_name": username.title(), "is_bot": is_bot}}
    if reply_text:
        msg["reply_to_message"] = {"text": reply_text}
    return {"update_id": mid, "message": msg}


def test_extract_cas_validation():
    assert all(is_pubkey(m) for m in (MINT_A, MINT_B, MINT_C))
    text = f"look {MINT_A} and {MINT_A} also So11111111111111111111111111111111111111112 and notbase58_0OIl"
    assert extract_cas(text) == [MINT_A]
    assert extract_cas("1111111111111111111111111111111111111111111111111111111111111111111111111") == []
    assert extract_cas(f"https://dexscreener.com/solana/{MINT_B}?x=1") == [MINT_B]


def test_auto_scan_records_first_scanner_and_replies(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    run(bot.handle_update(upd(f"ape this {MINT_A}", user_id=1, username="alice", mid=1)))
    assert len(tg.texts) == 1 and f"<code>{MINT_A}</code>" in tg.texts[0][1] and "First scan in this group" in tg.texts[0][1]
    row = st.get_scan(CHAT, MINT_A)
    assert row["display"] == "@alice" and row["user_id"] == "1" and row["is_bot"] == 0 and row["mcap"] == 100_000
    # bob scans later (after the 30s duplicate-reply window): alice keeps the first-scan credit
    clock["t"] += 3600
    dex.markets[MINT_A] = make_market(mint=MINT_A, symbol="9BB", mcap=250_000, liquidity_usd=30_000)
    run(bot.handle_update(upd(MINT_A, user_id=2, username="bob", mid=2)))
    assert "First scanned by @alice" in tg.texts[-1][1] and "2.5x" in tg.texts[-1][1]
    assert st.get_scan(CHAT, MINT_A)["display"] == "@alice"
    # the same coin in another group has its own first scanner
    row2, created = st.add_scan("-1002", MINT_A, "9BB", "n", "2", "bob", "@bob", False, clock["t"], 1, 1, 1)
    assert created and row2["display"] == "@bob"


def test_scan_shows_blocked_coins_instead_of_hiding_them(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    rug.sec[MINT_B] = make_sec(mint_authority_active=True)
    run(bot.handle_update(upd(MINT_B)))
    assert "Fails the bot's safety rules" in tg.texts[0][1] and "mint authority" in tg.texts[0][1]
    assert st.get_scan(CHAT, MINT_B) is not None


def test_scan_without_security_data_and_without_market(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    rug.sec.pop(MINT_C)
    run(bot.handle_update(upd(MINT_C)))
    assert "Security data unavailable" in tg.texts[0][1]
    run(bot.handle_update(upd("11111111111111111111111111111112", mid=5)))  # valid-looking but no market: silent
    assert len(tg.texts) == 1


def test_ignored_senders_and_chats(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    run(bot.handle_update(upd(MINT_A, chat_id="-5555")))             # chat not allowed
    run(bot.handle_update(upd(MINT_A, is_bot=True)))                 # other bots
    run(bot.handle_update(upd(MINT_A, chat_id="7", ctype="private", user_id=7)))  # private, not admin
    run(bot.handle_update(upd("/help@SomeOtherBot")))                # addressed to another bot
    assert tg.texts == [] and st.get_scan(CHAT, MINT_A) is None
    run(bot.handle_update(upd(MINT_A, chat_id="99", ctype="private", user_id=99)))
    assert len(tg.texts) == 1  # admin may use the bot in private


def test_cooldown_limits_rapid_scans(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    cfg.scan_user_cooldown = 5
    run(bot.handle_update(upd(MINT_A, mid=1)))
    run(bot.handle_update(upd(MINT_B, mid=2)))   # same user, 0s later -> ignored
    assert len(tg.texts) == 1
    clock["t"] += 6
    run(bot.handle_update(upd(MINT_B, mid=3)))
    assert len(tg.texts) == 2


def test_help_lists_all_commands(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    run(bot.handle_update(upd("/help@MyAlertBot")))
    for c in ("/pnl", "/ga", "/ga 7d", "/ga me", "/hr"):
        assert c in tg.texts[0][1]
    assert "/ga me" in HELP_TEXT


def test_pnl_card(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    run(bot.handle_update(upd("/pnl " + MINT_A, mid=1)))
    assert "Nobody has scanned" in tg.texts[-1][1] and tg.photos == []
    run(bot.handle_update(upd(MINT_A, mid=2)))
    clock["t"] += 120
    dex.markets[MINT_A] = make_market(mint=MINT_A, symbol="9BB", mcap=117_000, liquidity_usd=30_000)
    run(bot.handle_update(upd("/pnl " + MINT_A, mid=3)))
    chat, png, caption = tg.photos[-1]
    img = Image.open(io.BytesIO(png))
    assert img.size == (1600, 900) and img.format == "PNG"
    assert MINT_A in caption and "1.2x" in caption and "@alice" in caption
    # reply form: /pnl as a reply to a message containing the contract
    run(bot.handle_update(upd("/pnl", mid=4, reply_text=f"CA: {MINT_A}")))
    assert len(tg.photos) == 2
    run(bot.handle_update(upd("/pnl", mid=5)))
    assert "Usage" in tg.texts[-1][1]


def _seed(st, now):
    rows = [  # mint, user, display, bot, age_h, mcap, peak, last, liq, last_liq
        ("M1", "1", "@alice", 0, 3, 100_000, 650_000, 400_000, 20_000, 20_000),
        ("M2", "1", "@alice", 0, 5, 100_000, 120_000, 90_000, 20_000, 20_000),
        ("M3", "2", "@bob", 0, 30, 100_000, 100_000, 20_000, 20_000, 1_000),   # rugged
        ("M4", "bot", "Bot", 1, 50, 100_000, 300_000, 280_000, 20_000, 20_000),
        ("M5", "2", "@bob", 0, 24 * 10, 100_000, 140_000, 110_000, 20_000, 20_000),
        ("M6", "2", "@bob", 0, 0.2, 100_000, 100_000, 100_000, 20_000, 20_000),   # too fresh for /hr
    ]
    for mint, uid, disp, is_bot, age_h, mcap, peak, last, liq, lliq in rows:
        r, _ = st.add_scan(CHAT, mint, mint, mint, uid, disp.strip("@"), disp, is_bot, now - age_h * 3600, 1.0, mcap, liq)
        st.db.execute("UPDATE scans SET peak_mcap=?, last_mcap=?, last_liquidity=? WHERE id=?", (peak, last, lliq, r["id"]))
    st.db.commit()


def test_leaderboard_windows_and_me(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    now = clock["t"]
    _seed(st, now)
    assert parse_args(["7d", "me"]) == (7 * 86400, "last 7d", True)
    all_t = leaderboard_text(cfg, st, CHAT, [], "1", "@alice", now)
    assert all_t.index("M1") < all_t.index("M4") < all_t.index("M5") and "6.5x" in all_t and "liquidity gone" in all_t
    week = leaderboard_text(cfg, st, CHAT, ["7d"], "1", "@alice", now)
    assert "M5" not in week and "M1" in week
    mine = leaderboard_text(cfg, st, CHAT, ["me"], "1", "@alice", now)
    assert "M1" in mine and "M2" in mine and "M3" not in mine and "M4" not in mine
    assert "No scanned tokens" in leaderboard_text(cfg, st, CHAT, ["me"], "777", "@x", now)
    cfg.leaderboard_sort = "current"
    cur = leaderboard_text(cfg, st, CHAT, [], "1", "@alice", now)
    assert cur.index("M1") < cur.index("M4")


def test_hit_rate(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    now = clock["t"]
    assert "Not enough data" in hitrate_text(cfg, st, CHAT, [], "1", "@alice", now)
    _seed(st, now)
    t = hitrate_text(cfg, st, CHAT, [], "1", "@alice", now)
    # eligible = M1..M5 (M6 is too fresh); hits (peak >= 2x) = M1 (6.5x), M4 (3x) -> 2/5 = 40%
    assert "<b>5</b>" in t and "40%" in t and "(2/5)" in t
    assert "≥5x: 1" in t and "Dead (−70% or liquidity gone): 1" in t and "Bot alerts: 1/1" in t
    me = hitrate_text(cfg, st, CHAT, ["me"], "1", "@alice", now)
    assert "<b>2</b>" in me and "50%" in me


def test_ga_and_hr_commands(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    _seed(st, clock["t"])
    run(bot.handle_update(upd("/ga", mid=1)))
    run(bot.handle_update(upd("/hr 7d", mid=2)))
    run(bot.handle_update(upd("/ga me", mid=3)))
    assert "Group leaderboard" in tg.texts[0][1] and "Group hit rate" in tg.texts[1][1] and "Your scans" in tg.texts[2][1]


def test_moon_alerts_fire_once_per_level_and_ignore_illiquid_spikes(env):
    cfg, st, dex, rug, tg, bot, svc, clock = env
    run(bot.handle_update(upd(MINT_A)))
    mon = ScanMonitor(cfg, st, tg, dex, lambda: "@MyAlertBot")
    t0 = st.get_scan(CHAT, MINT_A)["ts"]
    # 3x: nothing
    dex.markets[MINT_A] = make_market(mint=MINT_A, symbol="9BB", mcap=300_000, liquidity_usd=30_000)
    run(mon.run_once(now=t0 + 120))
    assert tg.photos == []
    # a 9x spike on dust liquidity is ignored (and does not become the peak)
    dex.markets[MINT_A] = make_market(mint=MINT_A, symbol="9BB", mcap=900_000, liquidity_usd=500)
    run(mon.run_once(now=t0 + 240))
    assert tg.photos == [] and st.get_scan(CHAT, MINT_A)["peak_mcap"] == 300_000
    # real 5.5x: one moon alert with a card
    dex.markets[MINT_A] = make_market(mint=MINT_A, symbol="9BB", mcap=550_000, liquidity_usd=30_000)
    run(mon.run_once(now=t0 + 360))
    assert len(tg.photos) == 1 and "MOON ALERT" in tg.photos[0][2] and "5.5x" in tg.photos[0][2]
    assert tg.photos[0][1][:4] == b"\x89PNG"
    run(mon.run_once(now=t0 + 480))   # still 5.5x: no repeat
    assert len(tg.photos) == 1
    dex.markets[MINT_A] = make_market(mint=MINT_A, symbol="9BB", mcap=1_100_000, liquidity_usd=60_000)
    run(mon.run_once(now=t0 + 600))   # 11x: next milestone
    assert len(tg.photos) == 2 and "11x" in tg.photos[1][2]
    assert st.get_scan(CHAT, MINT_A)["peak_mcap"] == 1_100_000


@pytest.mark.parametrize("data", [
    CardData("UEI", "mmnlakorr", "Meme Coins", 1.168, 593_800, 693_300, 120, "@MyAlertBot"),
    CardData("LONGTICKERNAME", "A_very_long_username_here", "A very long group title", 250.5, 10_000, 2_505_000, 4 * 86400),
    CardData("RUG", "anon", "", 0.12, 200_000, 24_000, 7200, rugged=True),
])
def test_card_renders_for_edge_cases(data):
    img = Image.open(io.BytesIO(render_card(data)))
    assert img.size == (1600, 900)
