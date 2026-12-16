"""Scan loop: discover -> market data -> filters -> security -> score -> alert."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Optional

from .config import Config
from .engine import TIER_RANK, Decision, evaluate
from .formatter import format_alert
from .security import market_filter
from .scoring import compute_metrics, liquidity_points, momentum_points
from .storage import Storage

log = logging.getLogger("scanner")


class Scanner:
    def __init__(self, cfg: Config, storage: Storage, dex, gecko, rugcheck, telegram,
                 now_fn: Callable[[], float] = time.time):
        self.cfg = cfg
        self.st = storage
        self.dex = dex
        self.gecko = gecko
        self.rug = rugcheck
        self.tg = telegram
        self.now = now_fn
        self._cycle = 0
        self._sem = asyncio.Semaphore(cfg.rugcheck_concurrency)

    # ------------------------------------------------------------------ discovery
    async def discover(self) -> None:
        sources = [self.dex.discover(self._cycle)]
        if self.gecko is not None:
            sources.append(self.gecko.discover(self._cycle))
        results = await asyncio.gather(*sources, return_exceptions=True)
        now = self.now()
        new = 0
        for r in results:
            if isinstance(r, Exception):
                log.warning("discovery source failed: %s", r)
                continue
            for mint, src in r.items():
                if self.st.upsert_token(mint, src, now):
                    new += 1
        if new:
            self.st.incr_stat("discovered", new, now)
            log.info("discovered %d new tokens", new)

    # ------------------------------------------------------------------ one cycle
    async def run_cycle(self) -> None:
        self._cycle += 1
        await self.discover()
        now = self.now()
        self.st.prune_tokens(now, self.cfg.max_token_age_hours, self.cfg.max_active_candidates)
        due = self.st.due_tokens(now, self.cfg.max_eval_per_cycle)
        if not due:
            return
        markets = await self.dex.get_markets([r["mint"] for r in due])

        survivors = []
        for row in due:
            m = markets.get(row["mint"])
            if self._prefilter(row, m, now):
                survivors.append((row, m))
        self.st.commit()

        secs = await asyncio.gather(*[self._security(m) for _, m in survivors])

        pending: list[Decision] = []
        for (row, m), sec in zip(survivors, secs):
            d = self._decide(row, m, sec, now)
            if d is not None:
                pending.append(d)
        self.st.commit()
        await self._dispatch(pending, now)

    # ------------------------------------------------------------------ steps
    def _prefilter(self, row, m, now: float) -> bool:
        """Cheap market-data checks. Returns True if the token should go on to RugCheck."""
        mint = row["mint"]
        if m is None:
            strikes = (row["strikes"] or 0) + 1
            age_h = (now - row["first_seen_ts"]) / 3600
            if strikes >= 20 or age_h > 1.0 and strikes >= 5:
                self.st.update_token(mint, status="expired", reason="no_market_data")
            else:
                self.st.update_token(mint, strikes=strikes, next_check_ts=now + 60)
            return False

        self.st.update_token(mint, symbol=m.symbol, name=m.name)
        self.st.incr_stat("checks", 1, now)
        mf = market_filter(m, self.cfg)
        if mf is not None and not (self.cfg.outside_range_mode == "flag" and mf.code.startswith("mcap_")):
            if mf.expire:
                self.st.update_token(mint, status="expired", reason=mf.code)
            else:
                self.st.update_token(mint, next_check_ts=now + mf.recheck_seconds, reason=mf.code)
            if row["reason"] != mf.code:
                self.st.incr_stat(f"filter:{mf.code}", 1, now)
            return False

        # Can it possibly reach the watchlist score even with perfect legitimacy?
        x = compute_metrics(m)
        mom, _, _ = momentum_points(m, x, self.cfg)
        market_points = mom + liquidity_points(m, self.cfg)
        if market_points < self.cfg.prefilter_min_market_points:
            self.st.update_token(mint, next_check_ts=now + self.cfg.recheck_seconds, reason="weak_market_signals")
            if row["reason"] != "weak_market_signals":
                self.st.incr_stat("filter:weak_market_signals", 1, now)
            return False
        return True

    async def _security(self, m):
        async with self._sem:
            try:
                return await self.rug.get_security(m)
            except Exception:
                log.exception("security lookup failed for %s", m.mint)
                return None

    def _decide(self, row, m, sec, now: float) -> Optional[Decision]:
        mint = row["mint"]
        if sec is None:
            strikes = (row["strikes"] or 0) + 1
            if strikes >= self.cfg.security_max_strikes:
                self.st.update_token(mint, status="expired", reason="security_unavailable")
                self.st.incr_stat("block:security_unavailable", 1, now)
            else:
                self.st.update_token(mint, strikes=strikes, next_check_ts=now + self.cfg.security_retry_seconds,
                                     reason="security_pending")
            return None

        d = evaluate(m, sec, self.cfg)
        if d.blocked:
            code = d.blocked[0][0]
            if code == "rugged":
                self.st.update_token(mint, status="expired", reason=code)
            else:
                self.st.update_token(mint, next_check_ts=now + self.cfg.blocked_recheck_seconds, reason=code)
            if row["reason"] != code:
                self.st.incr_stat(f"block:{code}", 1, now)
            return None

        self.st.update_token(mint, next_check_ts=now + self.cfg.recheck_seconds, reason=d.tier or "below_threshold", strikes=0)
        if d.tier is None:
            return None
        ok, is_re = self._should_alert(d, now)
        return d if ok else None

    def _should_alert(self, d: Decision, now: float) -> tuple[bool, bool]:
        """First alert for a coin, or a re-alert on tier upgrade / score jump / new surge."""
        last = self.st.last_alert(d.market.mint)
        if last is None:
            return True, False
        if TIER_RANK[d.tier] > TIER_RANK[last["tier"]]:
            return True, True
        if d.total >= last["score"] + self.cfg.realert_score_jump:
            return True, True
        cooled = now - last["ts"] >= self.cfg.realert_cooldown_minutes * 60
        x = d.metrics
        surge = (x.accel5 is not None and x.accel5 >= self.cfg.realert_surge_accel
                 and x.m5_buy is not None and x.m5_buy >= 0.55)
        if cooled and surge and TIER_RANK[d.tier] >= TIER_RANK[last["tier"]]:
            return True, True
        return False, False

    async def _dispatch(self, pending: list[Decision], now: float) -> None:
        pending.sort(key=lambda d: (-TIER_RANK[d.tier], -d.total))
        for i, d in enumerate(pending):
            if self.st.count_alerts_since(now - 3600) >= self.cfg.max_alerts_per_hour:
                left = len(pending) - i
                self.st.incr_stat("cap_deferred", left, now)
                log.info("hourly alert cap reached, %d candidates deferred", left)
                break
            m = d.market
            first = self.st.first_alert(m.mint)
            ok = await self.tg.send(format_alert(d, first))
            if not ok:
                log.error("alert for %s was not delivered; will retry next cycle", m.mint)
                self.st.update_token(m.mint, next_check_ts=0)
                continue
            self.st.add_alert(m.mint, m.symbol, m.name, now, d.tier, d.labels, d.total,
                              m.price_usd, m.mcap, m.liquidity_usd, first is not None)
            if self.cfg.bot_alerts_count_as_scans:
                for cid in self.cfg.telegram_chat_ids:
                    self.st.add_scan(cid, m.mint, m.symbol, m.name, "bot", "", "Bot", True, now,
                                     m.price_usd, m.mcap, m.liquidity_usd)
            key = "alerts_realert" if first is not None else ("alerts_trade" if d.tier == "TRADE" else "alerts_watch")
            self.st.incr_stat(key, 1, now)
            self.st.commit()
            log.info("ALERT %s %s %s score=%.0f labels=%s", d.tier, m.symbol, m.mint, d.total, d.labels)
