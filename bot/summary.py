"""Daily performance summary."""
from __future__ import annotations

import statistics
import time
from collections import Counter
from html import escape
from typing import Optional

from .config import Config
from .storage import Storage, utc_day

BLOCK_TEXT = {
    "rugged": "flagged rugged", "mint_authority": "mint authority active", "freeze_authority": "freeze authority active",
    "dev_holding": "dev holding too high", "single_holder": "single holder too large", "bundle": "bundled/insider supply",
    "lp_unlocked": "LP not locked", "lp_unknown": "LP status unknown", "transfer_fee": "token transfer fee",
    "risk_flag": "RugCheck danger flag", "security_unavailable": "no RugCheck data",
}


def _cp_label(m: int) -> str:
    return f"{m}m" if m < 60 else f"{m // 60}h"


def _is_rug(a) -> bool:
    price_collapse = a["price"] and a["min_price"] is not None and a["min_price"] <= a["price"] * 0.1
    liq_collapse = a["liquidity"] and a["min_liquidity"] is not None and a["min_liquidity"] <= a["liquidity"] * 0.2
    return bool(price_collapse or liq_collapse)


def build_summary(cfg: Config, st: Storage, now: Optional[float] = None) -> str:
    now = now or time.time()
    since = now - 86400
    day = utc_day(now)
    stats = st.stats_for_day(day)

    alerts = st.db.execute("SELECT * FROM alerts WHERE ts>=? AND is_realert=0 ORDER BY ts", (since,)).fetchall()
    cps = st.db.execute(
        "SELECT c.minutes, c.return_pct, a.tier, a.labels FROM checkpoints c JOIN alerts a ON a.id=c.alert_id "
        "WHERE c.ts>=? AND a.is_realert=0 AND c.return_pct IS NOT NULL", (since,)).fetchall()

    lines = [f"📊 <b>Daily summary · {day} (UTC)</b>", ""]
    sent = {k: stats.get(k, 0) for k in ("alerts_trade", "alerts_watch", "alerts_realert")}
    lines.append(f"Alerts sent today: {sent['alerts_trade']} trade · {sent['alerts_watch']} watchlist · "
                 f"{sent['alerts_realert']} updates")
    lines.append(f"Tokens discovered: {stats.get('discovered', 0)} · checks run: {stats.get('checks', 0)} · "
                 f"filtered by market rules: {sum(v for k, v in stats.items() if k.startswith('filter:'))}")
    blocks = Counter({k[6:]: v for k, v in stats.items() if k.startswith("block:")})
    if blocks:
        top = ", ".join(f"{BLOCK_TEXT.get(k, k)} ({v})" for k, v in blocks.most_common(5))
        lines.append(f"Security blocks: {sum(blocks.values())} · top: {top}")
    if stats.get("cap_deferred"):
        lines.append(f"Held back by the hourly alert cap: {stats['cap_deferred']} candidate checks")

    lines.append("")
    if not alerts and not cps:
        lines.append("No alerted coins to evaluate in the last 24h.")
        return "\n".join(lines)

    lines.append(f"<b>Performance of alerted coins</b> (first alerts: {len(alerts)} in last 24h)")
    rows = ["window   n   win%   avg%   median%"]
    by_cp: dict[int, list[float]] = {}
    for c in cps:
        by_cp.setdefault(c["minutes"], []).append(c["return_pct"])
    for cp in sorted(cfg.checkpoints_minutes):
        vals = by_cp.get(cp, [])
        if not vals:
            rows.append(f"{_cp_label(cp):<7} {0:>3}   n/a")
            continue
        wins = sum(1 for v in vals if v > 0) / len(vals) * 100
        rows.append(f"{_cp_label(cp):<7} {len(vals):>3}  {wins:>4.0f}%  {statistics.mean(vals):>+6.0f}  "
                    f"{statistics.median(vals):>+7.0f}")
    lines.append("<pre>" + "\n".join(rows) + "</pre>")
    lines.append("<i>Return vs price at alert time. Win = price above alert price at that checkpoint.</i>")

    peaks = [(a, a["peak_price"] / a["price"]) for a in alerts if a["price"] and a["peak_price"]]
    if peaks:
        mfe = statistics.mean((p - 1) * 100 for _, p in peaks)
        dd = [(a["min_price"] / a["price"] - 1) * 100 for a in alerts if a["price"] and a["min_price"]]
        lines.append(f"Avg max gain after alert: {mfe:+.0f}% · avg max drawdown: {statistics.mean(dd):+.0f}%")
        best = max(peaks, key=lambda t: t[1])
        lines.append(f"Best: ${escape(best[0]['symbol'] or '?')} peaked {best[1]:.2f}x")
        worst = min(alerts, key=lambda a: (a["last_price"] or a["price"]) / a["price"] if a["price"] else 1)
        if worst["price"]:
            lines.append(f"Worst: ${escape(worst['symbol'] or '?')} now "
                         f"{((worst['last_price'] or worst['price']) / worst['price'] - 1) * 100:+.0f}%")
    if alerts:
        rugs = sum(1 for a in alerts if _is_rug(a))
        lines.append(f"Collapsed (price -90% or liquidity -80%): {rugs} of {len(alerts)}")

    # breakdown by tier and strategy (1h checkpoint)
    def win_rate(pred) -> str:
        vals = [c["return_pct"] for c in cps if c["minutes"] == 60 and pred(c)]
        if not vals:
            return "n/a"
        return f"{sum(1 for v in vals if v > 0) / len(vals):.0%} of {len(vals)}"

    lines.append("")
    lines.append("<b>1h win rate by group</b>")
    lines.append(f"Trade alerts: {win_rate(lambda c: c['tier'] == 'TRADE')} · "
                 f"Watchlist: {win_rate(lambda c: c['tier'] == 'WATCH')}")
    lines.append(f"⚡ Scalp: {win_rate(lambda c: c['labels'] == 'SCALP')} · "
                 f"🏃 Runner: {win_rate(lambda c: c['labels'] == 'RUNNER')} · "
                 f"Both: {win_rate(lambda c: 'SCALP' in c['labels'] and 'RUNNER' in c['labels'])}")
    lines.append("")
    lines.append("<i>Small samples are noisy. Judge the strategy over weeks, not a day.</i>")
    return "\n".join(lines)
