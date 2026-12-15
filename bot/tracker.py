"""Performance tracker: records how every alerted coin performed afterwards."""
from __future__ import annotations

import logging
import time
from typing import Optional

from .config import Config
from .storage import Storage

log = logging.getLogger("tracker")


def _grace_minutes(cp: int) -> float:
    return 10.0 if cp <= 60 else 30.0


class Tracker:
    """Polls each open alert's price; stores checkpoint returns, peak and worst price.

    Peak / drawdown are measured at poll time (every TRACK_INTERVAL_SECONDS), so a
    very short spike between polls can be missed.
    """

    def __init__(self, cfg: Config, storage: Storage, dex):
        self.cfg = cfg
        self.storage = storage
        self.dex = dex

    async def run_once(self, now: Optional[float] = None) -> None:
        now = now or time.time()
        alerts = self.storage.open_alerts()
        if not alerts:
            return
        markets = await self.dex.get_markets(sorted({a["mint"] for a in alerts}))
        last_cp = max(self.cfg.checkpoints_minutes)
        for a in alerts:
            m = markets.get(a["mint"])
            age_min = (now - a["ts"]) / 60.0
            price = m.price_usd if m and m.price_usd > 0 else None
            liq = m.liquidity_usd if m else None
            fields = {}
            if price is not None:
                fields.update(peak_price=max(a["peak_price"] or price, price),
                              min_price=min(a["min_price"] or price, price),
                              last_price=price, last_update_ts=now)
            if liq is not None:
                fields.update(min_liquidity=min(a["min_liquidity"] if a["min_liquidity"] is not None else liq, liq),
                              last_liquidity=liq)
            recorded = self.storage.checkpoint_minutes(a["id"])
            for cp in self.cfg.checkpoints_minutes:
                if cp in recorded or age_min < cp:
                    continue
                if price is not None and age_min <= cp + _grace_minutes(cp):
                    ret = (price / a["price"] - 1) * 100 if a["price"] else None
                    self.storage.add_checkpoint(a["id"], cp, now, price, ret, liq)
                    recorded.add(cp)
                elif age_min > cp + _grace_minutes(cp):
                    # missed the window (bot offline or no data): record as unavailable
                    self.storage.add_checkpoint(a["id"], cp, now, None, None, liq)
                    recorded.add(cp)
            if age_min >= last_cp and all(c in recorded for c in self.cfg.checkpoints_minutes):
                fields["done"] = 1
            if fields:
                self.storage.update_alert(a["id"], **fields)
        self.storage.commit()
