"""On-demand scans: analyse a pasted contract, record the first scan per group, build flex cards."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from html import escape
from typing import Optional

from .config import Config
from .engine import Decision, evaluate
from .formatter import format_scan
from .models import Market
from .pnlcard import CardData, fmt_ago, fmt_mult, fmt_usd, render_card
from .storage import Storage

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
CA_RE = re.compile(r"(?<![1-9A-HJ-NP-Za-km-z])[1-9A-HJ-NP-Za-km-z]{32,44}(?![1-9A-HJ-NP-Za-km-z])")
IGNORED_MINTS = {
    "So11111111111111111111111111111111111111112",   # wrapped SOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
}


@dataclass
class Caller:
    id: str
    username: str = ""
    display: str = ""   # plain text name shown on cards / leaderboards

    @classmethod
    def from_tg(cls, user: dict) -> "Caller":
        uname = user.get("username") or ""
        name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)
        return cls(str(user.get("id", "")), uname, f"@{uname}" if uname else (name or "anon"))


def is_pubkey(s: str) -> bool:
    """True if s is valid base58 that decodes to exactly 32 bytes (a Solana address)."""
    try:
        n = 0
        for ch in s:
            n = n * 58 + B58.index(ch)
    except ValueError:
        return False
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return len(body) + (len(s) - len(s.lstrip("1"))) == 32


def extract_cas(text: str) -> list[str]:
    seen, out = set(), []
    for m in CA_RE.finditer(text or ""):
        ca = m.group(0)
        if ca not in seen and ca not in IGNORED_MINTS and is_pubkey(ca):
            seen.add(ca)
            out.append(ca)
    return out


def scan_multiple(row) -> float:
    return ((row["last_mcap"] or row["mcap"]) / row["mcap"]) if row["mcap"] else 0.0


def peak_multiple(row) -> float:
    return (max(row["peak_mcap"] or 0, row["mcap"]) / row["mcap"]) if row["mcap"] else 0.0


def liquidity_gone(row) -> bool:
    return bool(row["liquidity"] and row["last_liquidity"] is not None and row["last_liquidity"] <= row["liquidity"] * 0.2)


def who(row) -> str:
    return "🤖 Bot" if row["is_bot"] else (row["display"] or "anon")


def card_for(row, mcap_now: float, now: float, handle: str, group: str) -> CardData:
    mult = mcap_now / row["mcap"] if row["mcap"] else 1.0
    caller = "Bot" if row["is_bot"] else (row["display"] or "anon")
    return CardData(symbol=row["symbol"] or "?", caller=caller, group=group, mult=mult, mcap_then=row["mcap"],
                    mcap_now=mcap_now, age_seconds=now - row["ts"], handle=handle, rugged=liquidity_gone(row))


def peak_card_for(row, now: float, handle: str, group: str) -> CardData:
    """Card of the highest market cap recorded since the first scan (never below the scan itself)."""
    peak = max(row["peak_mcap"] or 0, row["mcap"])
    card = card_for(row, peak, now, handle, group)
    card.peak = True
    return card


def peak_caption(row, now: float) -> str:
    peak = max(row["peak_mcap"] or 0, row["mcap"])
    mult = peak / row["mcap"] if row["mcap"] else 1.0
    when = ""
    if row["peak_ts"] and peak > row["mcap"]:
        when = f" · reached {fmt_ago(max(0, row['peak_ts'] - row['ts']))} after the scan"
    return (f"<b>${escape(row['symbol'] or '?')}</b> · peak <b>{fmt_mult(mult)}</b> since first scan by "
            f"{escape(who(row))}{when}\n"
            f"{fmt_usd(row['mcap'])} → {fmt_usd(peak)}\n<code>{row['mint']}</code>")


def card_caption(row, mult: float, now: float) -> str:
    return (f"<b>${escape(row['symbol'] or '?')}</b> · <b>{fmt_mult(mult)}</b> since first scan by "
            f"{escape(who(row))} · {fmt_ago(now - row['ts'])} ago\n"
            f"{fmt_usd(row['mcap'])} → {fmt_usd(row['mcap'] * mult)}\n<code>{row['mint']}</code>")


async def render_async(card: CardData) -> bytes:
    return await asyncio.to_thread(render_card, card)


class ScanService:
    def __init__(self, cfg: Config, st: Storage, dex, rug, now_fn=time.time):
        self.cfg, self.st, self.dex, self.rug, self.now = cfg, st, dex, rug, now_fn

    async def analyze(self, mint: str) -> Optional[Decision]:
        m: Optional[Market] = (await self.dex.get_markets([mint])).get(mint)
        if m is None or m.mcap <= 0:
            return None
        sec = await self.rug.get_security(m)
        return Decision(market=m) if sec is None else evaluate(m, sec, self.cfg, force_score=True)

    async def scan(self, chat_id: str, caller: Caller, mint: str) -> Optional[tuple[str, bool]]:
        """Scan a coin for a group. Returns (reply_text, is_first_scan) or None if no market exists."""
        d = await self.analyze(mint)
        if d is None:
            return None
        m, now = d.market, self.now()
        row, created = self.st.add_scan(chat_id, mint, m.symbol, m.name, caller.id, caller.username,
                                        caller.display, False, now, m.price_usd, m.mcap, m.liquidity_usd)
        if not created:  # keep the tracked market data fresh while we have it
            self.st.update_scan_market(row["id"], m.mcap, m.price_usd, m.liquidity_usd, now,
                                       m.liquidity_usd >= self.cfg.moon_min_liquidity)
            self.st.commit()
        label = escape(who(row))
        return format_scan(d, row, created, now, label), created
