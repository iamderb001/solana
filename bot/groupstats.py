"""/ga leaderboard and /hr hit-rate text builders."""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from html import escape
from typing import Optional

from .config import Config
from .pnlcard import fmt_ago
from .scans import liquidity_gone, peak_multiple, scan_multiple, who
from .storage import Storage

WINDOW_RE = re.compile(r"^(\d{1,3})([hd])$")


def parse_args(args: list[str]) -> tuple[Optional[float], str, bool]:
    """-> (window seconds or None for all-time, label, me)"""
    window, label, me = None, "all time", False
    for a in (x.lower() for x in args):
        if a == "me":
            me = True
        elif a in ("all", "alltime"):
            window, label = None, "all time"
        elif (mt := WINDOW_RE.match(a)):
            n, unit = int(mt.group(1)), mt.group(2)
            if n > 0:
                window = n * (3600 if unit == "h" else 86400)
                label = f"last {n}{unit}"
    return window, label, me


def _mx(x: float) -> str:
    return f"{x:.1f}x" if x < 100 else f"{x:,.0f}x"


def leaderboard_text(cfg: Config, st: Storage, chat_id: str, args: list[str], user_id: str, user_name: str,
                     now: float) -> str:
    window, label, me = parse_args(args)
    rows = st.scans_for(chat_id, now - window if window else None, user_id if me else None)
    sort_label = "peak gain" if cfg.leaderboard_sort == "peak" else "current gain"
    title = f"🏆 <b>{'Your scans' if me else 'Group leaderboard'}</b> · {label} · by {sort_label}"
    if me:
        title += f"\n{escape(user_name)}"
    if not rows:
        return title + "\n\nNo scanned tokens in this window yet. Paste a contract address to scan one."
    key = peak_multiple if cfg.leaderboard_sort == "peak" else scan_multiple
    ranked = sorted(rows, key=lambda r: (key(r), r["ts"]), reverse=True)[:cfg.leaderboard_size]
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [title, ""]
    for i, r in enumerate(ranked, 1):
        link = f'<a href="https://dexscreener.com/solana/{r["mint"]}">${escape(r["symbol"] or "?")}</a>'
        cur = "☠️ liquidity gone" if liquidity_gone(r) else f"now {_mx(scan_multiple(r))}"
        by = "" if me else f" · {escape(who(r))[:18]}"
        lines.append(f"{medals.get(i, f'{i}.')} {link} · <b>{_mx(peak_multiple(r))}</b> peak · {cur}{by} · "
                     f"{fmt_ago(now - r['ts'])} ago")
    lines += ["", f"<i>{len(rows)} token(s) scanned · gains measured from the market cap at first scan.</i>"]
    return "\n".join(lines)


def _is_dead(r) -> bool:
    return scan_multiple(r) <= 0.3 or liquidity_gone(r)


def hitrate_text(cfg: Config, st: Storage, chat_id: str, args: list[str], user_id: str, user_name: str,
                 now: float) -> str:
    window, label, me = parse_args(args)
    rows = st.scans_for(chat_id, now - window if window else None, user_id if me else None)
    min_age = cfg.hr_min_age_minutes * 60
    eligible = [r for r in rows if now - r["ts"] >= min_age]
    title = f"🎯 <b>{'Your hit rate' if me else 'Group hit rate'}</b> · {label}"
    if me:
        title += f"\n{escape(user_name)}"
    if not eligible:
        return (title + f"\n\nNot enough data yet: scans need at least {cfg.hr_min_age_minutes:.0f} minutes of "
                f"history before they count ({len(rows)} scanned so far).")
    hit_x = cfg.hit_multiple
    peaks = [peak_multiple(r) for r in eligible]
    hits = sum(1 for p in peaks if p >= hit_x)
    n = len(eligible)
    lines = [title, "",
             f"Tokens scanned (≥{cfg.hr_min_age_minutes:.0f}m old): <b>{n}</b>",
             f"Hit rate (peaked ≥{hit_x:g}x): <b>{hits / n:.0%}</b> ({hits}/{n})",
             f"≥5x: {sum(1 for p in peaks if p >= 5)} · ≥10x: {sum(1 for p in peaks if p >= 10)}",
             f"Median peak: {_mx(statistics.median(peaks))} · average peak: {_mx(statistics.mean(peaks))}",
             f"Dead (−70% or liquidity gone): {sum(1 for r in eligible if _is_dead(r))}"]
    best = max(eligible, key=peak_multiple)
    lines.append(f"Best: ${escape(best['symbol'] or '?')} {_mx(peak_multiple(best))} by {escape(who(best))}")

    if not me:
        bot_rows = [r for r in eligible if r["is_bot"]]
        mem_rows = [r for r in eligible if not r["is_bot"]]
        parts = []
        for name, grp in (("🤖 Bot alerts", bot_rows), ("👥 Members", mem_rows)):
            if grp:
                h = sum(1 for r in grp if peak_multiple(r) >= hit_x)
                parts.append(f"{name}: {h}/{len(grp)} ({h / len(grp):.0%})")
        if len(parts) == 2:
            lines += ["", " · ".join(parts)]
        by_user = defaultdict(list)
        for r in mem_rows:
            by_user[(r["user_id"], r["display"])].append(r)
        board = []
        for (_, disp), grp in by_user.items():
            if len(grp) >= 3:
                h = sum(1 for r in grp if peak_multiple(r) >= hit_x)
                board.append((h / len(grp), len(grp), disp))
        if board:
            board.sort(reverse=True)
            lines.append("Top scanners (3+ scans): " + " · ".join(
                f"{escape(d)} {rate:.0%} ({c})" for rate, c, d in board[:3]))
    lines += ["", "<i>Peaks are measured from the market cap at first scan; small samples are noisy.</i>"]
    return "\n".join(lines)
