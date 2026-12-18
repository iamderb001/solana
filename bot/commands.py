"""Telegram command handling: /pnl /pnnl /ga /hr /help, plus auto-scan of pasted contract addresses."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from .config import Config
from .groupstats import hitrate_text, leaderboard_text
from .pnlcard import fmt_mult
from .scans import (Caller, ScanService, card_caption, card_for, extract_cas, is_pubkey, peak_caption,
                    peak_card_for, render_async)
from .storage import Storage

log = logging.getLogger("commands")

MENU = [
    ("pnl", "PnL card for a scanned coin: /pnl <contract>"),
    ("pnnl", "Peak PnL card: highest point a coin reached since first scan: /pnnl <contract>"),
    ("ga", "Leaderboard of scanned tokens: /ga, /ga 7d, /ga me"),
    ("hr", "Group hit rate: /hr, /hr 7d, /hr me"),
    ("help", "Show all commands"),
]

HELP_TEXT = (
    "🤖 <b>Commands</b>\n\n"
    "/pnl &lt;contract&gt; · PnL card (image) for a coin scanned in this group. "
    "You can also reply to a message that contains the contract with /pnl\n"
    "/pnnl &lt;contract&gt; · same card, but shows the <b>peak</b> the coin reached since it was first scanned, "
    "not the current price (also works as a reply)\n"
    "/ga · leaderboard of this group's scanned tokens, ranked by gain since first scan\n"
    "/ga 7d · same, only tokens first scanned in the last 7 days (also 24h, 30d, all)\n"
    "/ga me · only the tokens you scanned first\n"
    "/hr · group hit rate: how often scanned tokens actually pumped (also /hr 7d, /hr me)\n"
    "/help · this list\n\n"
    "<b>Auto-scan:</b> paste a Solana contract address in the group and I reply with a scan. "
    "The first person to scan a coin in a group is recorded, and gains are measured from the market cap at that first scan.\n"
    "<b>Moon alerts:</b> I ping the group when a scanned coin is up 5x or more from its first-scan market cap.\n"
    "<i>Alerts and scans are information only, not financial advice.</i>"
)


class CommandBot:
    def __init__(self, cfg: Config, st: Storage, tg, dex, svc: ScanService, handle_fn: Callable[[], str],
                 now_fn: Callable[[], float] = time.time):
        self.cfg, self.st, self.tg, self.dex, self.svc, self.handle_fn, self.now = cfg, st, tg, dex, svc, handle_fn, now_fn
        self._offset = None
        self._user_last: dict[tuple[str, str], float] = {}
        self._mint_last: dict[tuple[str, str], float] = {}
        self._titles: dict[str, str] = {}

    # ------------------------------------------------------------------ polling
    async def poll_once(self) -> None:
        if self._offset is None:
            stored = self.st.get_meta("tg_offset")
            if stored:
                self._offset = int(stored)
            else:  # first start: skip any backlog so old commands are not answered
                ups = await self.tg.get_updates(-1, 0)
                self._offset = (ups[-1]["update_id"] + 1) if ups else 0
                self.st.set_meta("tg_offset", str(self._offset))
        updates = await self.tg.get_updates(self._offset, 25)
        if updates is None:
            await asyncio.sleep(5)
            return
        for u in updates:
            self._offset = u["update_id"] + 1
            try:
                await self.handle_update(u)
            except Exception:
                log.exception("failed to handle update %s", u.get("update_id"))
        if updates:
            self.st.set_meta("tg_offset", str(self._offset))

    # ------------------------------------------------------------------ routing
    def _allowed(self, chat: dict, user: dict) -> bool:
        if str(chat.get("id")) in self.cfg.allowed_chat_ids:
            return True
        return chat.get("type") == "private" and str(user.get("id")) in self.cfg.admin_user_ids

    def _cooldown_ok(self, chat_id: str, user_id: str) -> bool:
        now = self.now()
        last = self._user_last.get((chat_id, user_id), 0.0)
        if now - last < self.cfg.scan_user_cooldown:
            return False
        self._user_last[(chat_id, user_id)] = now
        return True

    async def handle_update(self, u: dict) -> None:
        msg = u.get("message")
        if not msg:
            return
        chat, user = msg.get("chat") or {}, msg.get("from") or {}
        if user.get("is_bot") or not self._allowed(chat, user):
            return
        chat_id = str(chat["id"])
        title = chat.get("title") or ""
        if title and self._titles.get(chat_id) != title:
            self._titles[chat_id] = title
            self.st.upsert_chat(chat_id, title, chat.get("type", ""))
        text = msg.get("text") or msg.get("caption") or ""
        for ent in (msg.get("entities") or []) + (msg.get("caption_entities") or []):
            if ent.get("url"):
                text += " " + ent["url"]
        if not text:
            return
        mid = msg.get("message_id")
        if text.startswith("/"):
            await self._command(chat, user, msg, text, mid)
        elif self.cfg.auto_scan:
            await self._auto_scan(chat, user, text, mid)

    async def _command(self, chat: dict, user: dict, msg: dict, text: str, mid) -> None:
        parts = text.split()
        cmd = parts[0][1:].lower()
        if "@" in cmd:
            cmd, target = cmd.split("@", 1)
            if self.tg.bot_username and target.lower() != self.tg.bot_username.lower():
                return  # addressed to another bot
        args = parts[1:]
        chat_id, user_id = str(chat["id"]), str(user.get("id"))
        caller = Caller.from_tg(user)
        now = self.now()
        if cmd in ("start", "help"):
            await self.tg.send_to(chat_id, HELP_TEXT, mid)
        elif cmd == "ga":
            await self.tg.send_to(chat_id, leaderboard_text(self.cfg, self.st, chat_id, args, user_id,
                                                            caller.display, now), mid)
        elif cmd == "hr":
            await self.tg.send_to(chat_id, hitrate_text(self.cfg, self.st, chat_id, args, user_id,
                                                        caller.display, now), mid)
        elif cmd in ("pnl", "pnnl"):
            if self._cooldown_ok(chat_id, user_id):
                await self._pnl(chat_id, args, msg, mid, peak=cmd == "pnnl")

    # ------------------------------------------------------------------ /pnl
    async def _pnl(self, chat_id: str, args: list[str], msg: dict, mid, peak: bool = False) -> None:
        name = "/pnnl" if peak else "/pnl"
        mint = next((a for a in args if is_pubkey(a)), None)
        if mint is None:
            replied = (msg.get("reply_to_message") or {})
            found = extract_cas((replied.get("text") or replied.get("caption") or ""))
            mint = found[0] if found else None
        if mint is None:
            await self.tg.send_to(chat_id, f"Usage: <code>{name} &lt;contract address&gt;</code> "
                                  f"(or reply to a message containing the contract with {name})", mid)
            return
        row = self.st.get_scan(chat_id, mint)
        if row is None:
            await self.tg.send_to(chat_id, "Nobody has scanned that coin in this group yet. "
                                  f"Paste the contract address here to scan it first, then use {name}.", mid)
            return
        now = self.now()
        m = (await self.dex.get_markets([mint])).get(mint)
        mcap_now = row["last_mcap"] or row["mcap"]
        if m is not None and m.mcap > 0:
            mcap_now = m.mcap
            self.st.update_scan_market(row["id"], m.mcap, m.price_usd, m.liquidity_usd, now,
                                       m.liquidity_usd >= self.cfg.moon_min_liquidity)
            self.st.commit()
            row = self.st.get_scan(chat_id, mint)
        mult = mcap_now / row["mcap"] if row["mcap"] else 1.0
        group = self.st.chat_title(chat_id)
        card = (peak_card_for(row, now, self.handle_fn(), group) if peak
                else card_for(row, mcap_now, now, self.handle_fn(), group))
        caption = peak_caption(row, now) if peak else card_caption(row, mult, now)
        try:
            png = await render_async(card)
        except Exception:
            log.exception("card render failed")
            await self.tg.send_to(chat_id, caption, mid)
            return
        if not await self.tg.send_photo(chat_id, png, caption, mid):
            await self.tg.send_to(chat_id, caption, mid)

    # ------------------------------------------------------------------ auto-scan
    async def _auto_scan(self, chat: dict, user: dict, text: str, mid) -> None:
        cas = extract_cas(text)[: self.cfg.max_cas_per_message]
        if not cas:
            return
        chat_id, user_id = str(chat["id"]), str(user.get("id"))
        caller = Caller.from_tg(user)
        for ca in cas:
            now = self.now()
            if now - self._mint_last.get((chat_id, ca), 0.0) < 30:
                continue  # already answered moments ago
            if not self._cooldown_ok(chat_id, user_id):
                return
            try:
                res = await self.svc.scan(chat_id, caller, ca)
            except Exception:
                log.exception("scan failed for %s", ca)
                continue
            if res is None:
                if chat.get("type") == "private":
                    await self.tg.send_to(chat_id, "No market found for that address yet.", mid)
                continue
            self._mint_last[(chat_id, ca)] = now
            await self.tg.send_to(chat_id, res[0], mid)
