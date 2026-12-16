"""Solana memecoin alert bot: scans, scores and sends contract addresses to Telegram. Never trades."""
from __future__ import annotations

import asyncio
import logging
import signal
import sys
import time
from datetime import datetime, timezone

from bot.commands import MENU, CommandBot
from bot.config import Config
from bot.dexscreener import DexScreener
from bot.geckoterminal import GeckoTerminal
from bot.http import Http
from bot.rugcheck import RugCheck
from bot.scanmonitor import ScanMonitor
from bot.scanner import Scanner
from bot.scans import ScanService
from bot.storage import Storage, utc_day
from bot.summary import build_summary
from bot.telegram import Telegram
from bot.tracker import Tracker

log = logging.getLogger("main")


async def supervise(name: str, fn, interval: float, stop: asyncio.Event) -> None:
    """Run fn forever; a crash is logged and retried, never fatal."""
    while not stop.is_set():
        try:
            await fn()
        except Exception:
            log.exception("%s crashed, retrying", name)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass


async def main() -> int:
    cfg = Config.from_env()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    problems = cfg.problems()
    if problems:
        for p in problems:
            log.error("Config error: %s", p)
        return 1

    http = Http({"dex_profiles": 1.1, "dex_pairs": 0.25, "gecko": 2.2, "rugcheck": cfg.rugcheck_min_interval})
    storage = Storage(cfg.data_dir)
    dex, gecko = DexScreener(http), GeckoTerminal(http)
    rug = RugCheck(http, cfg.rugcheck_cache_minutes, cfg.extra_exclude_holders)
    tg = Telegram(http, cfg.telegram_token, cfg.telegram_chat_ids, cfg.dry_run)
    scanner = Scanner(cfg, storage, dex, gecko, rug, tg)
    tracker = Tracker(cfg, storage, dex)
    handle_fn = lambda: cfg.bot_handle or tg.handle  # noqa: E731
    commands = CommandBot(cfg, storage, tg, dex, ScanService(cfg, storage, dex, rug), handle_fn)
    monitor = ScanMonitor(cfg, storage, tg, dex, handle_fn)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    async def summary_tick() -> None:
        now = datetime.now(timezone.utc)
        today = utc_day()
        if now.hour >= cfg.summary_hour_utc and storage.get_meta("last_summary_day") != today:
            if await tg.send(build_summary(cfg, storage)):
                storage.set_meta("last_summary_day", today)

    await tg.init(MENU, storage.upsert_chat)
    log.info("Starting. data=%s db=%s dry_run=%s", cfg.data_dir, storage.path, cfg.dry_run)
    await tg.send(
        "🤖 <b>Solana alert bot started</b>\n"
        f"Range ${cfg.min_mcap:,.0f} - ${cfg.max_mcap:,.0f} · scan every {cfg.scan_interval:.0f}s · "
        f"max {cfg.max_alerts_per_hour} alerts/hour · daily summary {cfg.summary_hour_utc:02d}:00 UTC\n"
        "Commands: /pnl /ga /hr /help · paste a contract address to scan it.\n"
        "Alerts only. This bot never trades.")

    tasks = [
        asyncio.create_task(supervise("scanner", scanner.run_cycle, cfg.scan_interval, stop)),
        asyncio.create_task(supervise("tracker", tracker.run_once, cfg.track_interval, stop)),
        asyncio.create_task(supervise("summary", summary_tick, 60, stop)),
        asyncio.create_task(supervise("scan-monitor", monitor.run_once, cfg.monitor_interval, stop)),
    ]
    if cfg.telegram_token:
        tasks.append(asyncio.create_task(supervise("commands", commands.poll_once, 0.5, stop)))
    await stop.wait()
    log.info("Shutting down")
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await http.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
