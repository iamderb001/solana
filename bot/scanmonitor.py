"""Tracks every first-scanned coin (by the bot or members) and sends moon alerts."""
from __future__ import annotations

import logging
import time
from html import escape
from typing import Callable, Optional

from .config import Config
from .pnlcard import fmt_ago, fmt_mult, fmt_usd
from .scans import card_for, render_async, who
from .storage import Storage

log = logging.getLogger("monitor")


class ScanMonitor:
    """Refreshes market cap / peak for tracked scans and pings the group at 5x, 10x, ... since first scan.

    Coins younger than 24h are refreshed every cycle, older ones every ~10 minutes.
    A peak or moon level only counts while liquidity is real (MOON_MIN_LIQUIDITY_USD).
    """

    def __init__(self, cfg: Config, st: Storage, tg, dex, handle_fn: Callable[[], str]):
        self.cfg, self.st, self.tg, self.dex, self.handle_fn = cfg, st, tg, dex, handle_fn

    @staticmethod
    def _due(row, now: float) -> bool:
        interval = 55 if now - row["ts"] < 86400 else 600
        return now - (row["last_ts"] or row["ts"]) >= interval

    async def run_once(self, now: Optional[float] = None) -> None:
        now = now or time.time()
        rows = [r for r in self.st.active_scans(now, self.cfg.scan_track_days) if self._due(r, now)]
        if not rows:
            return
        markets = await self.dex.get_markets(sorted({r["mint"] for r in rows}))
        for r in rows:
            m = markets.get(r["mint"])
            if m is None or m.mcap <= 0 or not r["mcap"]:
                continue
            solid = m.liquidity_usd >= self.cfg.moon_min_liquidity
            self.st.update_scan_market(r["id"], m.mcap, m.price_usd, m.liquidity_usd, now, solid)
            mult = m.mcap / r["mcap"]
            crossed = [x for x in self.cfg.moon_multiples if x <= mult and x > (r["moon_level"] or 0)]
            if solid and crossed:
                level = max(crossed)
                self.st.set_moon_level(r["id"], level)  # recorded first so a send failure cannot cause a repeat spam
                await self._moon_alert(r, m.mcap, mult, level, now)
        self.st.commit()

    async def _moon_alert(self, row, mcap_now: float, mult: float, level: float, now: float) -> None:
        caption = (f"🌙 <b>MOON ALERT</b> · <b>${escape(row['symbol'] or '?')}</b> is up <b>{fmt_mult(mult)}</b> "
                   f"since first scan\nFirst scanned by {escape(who(row))} {fmt_ago(now - row['ts'])} ago at "
                   f"{fmt_usd(row['mcap'])} → now {fmt_usd(mcap_now)}\n<code>{row['mint']}</code>")
        group = self.st.chat_title(row["chat_id"])
        try:
            png = await render_async(card_for(row, mcap_now, now, self.handle_fn(), group))
            ok = await self.tg.send_photo(row["chat_id"], png, caption)
        except Exception:
            log.exception("moon card failed for %s", row["mint"])
            ok = False
        if not ok:
            await self.tg.send_to(row["chat_id"], caption)
        log.info("MOON %s %.1fx in chat %s", row["symbol"], mult, row["chat_id"])
