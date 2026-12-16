"""Telegram message builders (HTML parse mode)."""
from __future__ import annotations

from html import escape
from typing import Optional

from .engine import Decision
from .scoring import AVAILABLE_MAX, LEGIT_MAX, LIQ_MAX, MOM_MAX

LABEL_TEXT = {"SCALP": "⚡ SCALP", "RUNNER": "🏃 RUNNER"}


def fmt_usd(n: Optional[float]) -> str:
    if n is None:
        return "n/a"
    n = float(n)
    if n >= 1e9:
        return f"${n / 1e9:.2f}B"
    if n >= 1e6:
        return f"${n / 1e6:.2f}M"
    if n >= 1e3:
        return f"${n / 1e3:.1f}K"
    return f"${n:,.0f}"


def fmt_price(p: float) -> str:
    if p <= 0:
        return "n/a"
    if p >= 1:
        return f"${p:,.4f}"
    if p >= 0.01:
        return f"${p:.5f}"
    s = f"{p:.12f}".rstrip("0")
    # compress long leading zeros, e.g. 0.0000001234 -> 0.0₆1234
    dec = s.split(".")[1] if "." in s else ""
    zeros = len(dec) - len(dec.lstrip("0"))
    if zeros >= 4:
        sub = "".join("₀₁₂₃₄₅₆₇₈₉"[int(c)] for c in str(zeros))
        return f"$0.0{sub}{dec.lstrip('0')[:5]}"
    return f"${p:.8f}".rstrip("0")


def fmt_pct(v: Optional[float], digits: int = 1) -> str:
    return "n/a" if v is None else f"{v:.{digits}f}%"


def fmt_age(minutes: Optional[float]) -> str:
    if minutes is None:
        return "n/a"
    if minutes < 90:
        return f"{minutes:.0f}m"
    if minutes < 48 * 60:
        return f"{minutes / 60:.1f}h"
    return f"{minutes / 1440:.1f}d"


def label_text(labels: list[str]) -> str:
    if len(labels) == 2:
        return "⚡🏃 BOTH (SCALP + RUNNER)"
    if labels:
        return LABEL_TEXT.get(labels[0], labels[0])
    return "no strategy setup confirmed yet"


def _volume_trend(d: Decision) -> str:
    x = d.metrics
    parts = []
    if x.accel5 is not None:
        parts.append(f"5m pace {x.accel5:.1f}x 1h avg")
    if x.accel1 is not None:
        parts.append(f"1h {x.accel1:.1f}x 6h avg")
    return " · ".join(parts) or "n/a"


def links(m) -> str:
    dex = m.url or f"https://dexscreener.com/solana/{m.pair_address or m.mint}"
    return (f'<a href="{escape(dex, quote=True)}">DexScreener</a> · '
            f'<a href="https://rugcheck.xyz/tokens/{m.mint}">RugCheck</a> · '
            f'<a href="https://birdeye.so/token/{m.mint}?chain=solana">Birdeye</a> · '
            f'<a href="https://solscan.io/token/{m.mint}">Solscan</a>')


def format_alert(d: Decision, first_alert=None) -> str:
    m, s, sc, x = d.market, d.security, d.score, d.metrics
    if d.tier == "TRADE":
        head = "🟢 <b>TRADE ALERT</b> · " + ("🔥 Strong candidate" if d.strong else "✅ Potential candidate")
    else:
        head = "👀 <b>WATCHLIST</b> · not a confirmed setup"
    if first_alert is not None:
        head = "🔁 <b>UPDATE</b> · " + head

    lines = [head, ""]
    lines.append(f"<b>{escape(m.name or m.symbol or 'Unknown')}</b> (${escape(m.symbol or '?')})")
    lines.append(f"Strategy: <b>{label_text(d.labels)}</b>")
    lines.append("")
    lines.append("📋 Contract address (tap to copy):")
    lines.append(f"<code>{m.mint}</code>")
    lines.append("")
    lines.append(f"💰 MCap {fmt_usd(m.mcap)}{' (FDV)' if m.mcap_from_fdv else ''} · Price {fmt_price(m.price_usd)}")
    lines.append(f"💧 Liquidity {fmt_usd(m.liquidity_usd)} · 24h Vol {fmt_usd(m.vol_h24)} · Age {fmt_age(x.age_min)}")
    lines.append(f"📈 Volume trend: {_volume_trend(d)}")
    lines.append(f"🔄 1h: {m.buys_h1} buys / {m.sells_h1} sells · price {m.chg_h1:+.0f}% (5m {m.chg_m5:+.0f}%, 6h {m.chg_h6:+.0f}%)")
    lines.append("")
    lines.append("🛡 <b>Holders &amp; contract</b>")
    lines.append(f"Dev {fmt_pct(s.dev_pct)} · Top holder {fmt_pct(s.top_holder_pct)} · Top 10 {fmt_pct(s.top10_pct, 0)}")
    lines.append(f"Bundled/insider {fmt_pct(s.insider_pct, 0)} · Holders {s.total_holders if s.total_holders is not None else 'n/a'}")
    lp = "n/a" if s.lp_locked_pct is None else f"{s.lp_locked_pct:.0f}% locked/burned"
    if m.dex_id == "pumpfun":
        lp = "bonding curve (pre-migration)"
    lines.append(f"Mint &amp; freeze authority: revoked ✅ · LP: {lp}")
    lines.append("")
    lines.append(f"🎯 <b>Score {sc.total:.0f}/100</b> <i>(on-chain only)</i>")
    lines.append(f"Legitimacy {sc.legitimacy:.0f}/{LEGIT_MAX:.0f} · Momentum {sc.momentum:.0f}/{MOM_MAX:.0f} · "
                 f"Liquidity {sc.liquidity:.0f}/{LIQ_MAX:.0f}  <i>(raw {sc.raw:.0f}/{AVAILABLE_MAX:.0f}, scaled to 100)</i>")
    lines.append("Narrative: N/A · Community: N/A <i>(need social data, not used)</i>")

    why = [f"{LABEL_TEXT[k]}: {escape(v)}" for k, v in d.strategy_notes.items()]
    why += [escape(r) for r in sc.reasons[:3]]
    if why:
        lines.append("")
        lines.append("✅ <b>Why</b>")
        lines += [f"• {w}" for w in why[:5]]
    if d.warnings:
        lines.append("")
        lines.append("⚠️ <b>Watch out</b>")
        lines += [f"• {escape(w)}" for w in d.warnings[:5]]
    if m.socials:
        lines.append("")
        lines.append("Socials listed: " + ", ".join(escape(x_) for x_ in m.socials))

    if first_alert is not None and first_alert["price"]:
        chg = (m.price_usd / first_alert["price"] - 1) * 100
        lines.append("")
        lines.append(f"Since first alert: price {chg:+.0f}% · first alert score {first_alert['score']:.0f}")

    lines.append("")
    lines.append(links(m))
    lines.append("<i>Alert only, not financial advice. New Solana tokens are extremely risky and can rug at any time.</i>")
    return "\n".join(lines)


def format_scan(d: Decision, first, created: bool, now: float, first_label: str) -> str:
    """Reply for a pasted contract address (on-demand scan). `first` is the first-scan row for this group."""
    from .pnlcard import fmt_ago, fmt_mult  # local import keeps Pillow out of the alert path
    m, s, sc = d.market, d.security, d.score
    lines = [f"🔎 <b>SCAN</b> · <b>{escape(m.name or m.symbol or 'Unknown')}</b> (${escape(m.symbol or '?')})", ""]
    lines.append("📋 Contract address (tap to copy):")
    lines.append(f"<code>{m.mint}</code>")
    lines.append("")
    age = m.age_minutes
    lines.append(f"💰 MCap {fmt_usd(m.mcap)}{' (FDV)' if m.mcap_from_fdv else ''} · Price {fmt_price(m.price_usd)}")
    lines.append(f"💧 Liquidity {fmt_usd(m.liquidity_usd)} · 24h Vol {fmt_usd(m.vol_h24)} · Age {fmt_age(age)}")
    lines.append(f"🔄 1h: {m.buys_h1} buys / {m.sells_h1} sells · price {m.chg_h1:+.0f}% (5m {m.chg_m5:+.0f}%, 6h {m.chg_h6:+.0f}%)")

    if s is None:
        lines += ["", "❔ <b>Security data unavailable</b> (no RugCheck report yet). Treat with extra caution."]
    else:
        lines += ["", "🛡 <b>Holders &amp; contract</b>",
                  f"Dev {fmt_pct(s.dev_pct)} · Top holder {fmt_pct(s.top_holder_pct)} · Top 10 {fmt_pct(s.top10_pct, 0)}",
                  f"Bundled/insider {fmt_pct(s.insider_pct, 0)} · Holders {s.total_holders if s.total_holders is not None else 'n/a'}"]
        auth = "revoked ✅" if not (s.mint_authority_active or s.freeze_authority_active) else (
            "ACTIVE ⚠️ (" + ", ".join(n for n, on in (("mint", s.mint_authority_active),
                                                    ("freeze", s.freeze_authority_active)) if on) + ")")
        lp = "n/a" if s.lp_locked_pct is None else f"{s.lp_locked_pct:.0f}% locked/burned"
        if m.dex_id == "pumpfun":
            lp = "bonding curve (pre-migration)"
        lines.append(f"Mint &amp; freeze authority: {auth} · LP: {lp}")
        if sc:
            lines.append(f"🎯 Score <b>{sc.total:.0f}/100</b> <i>(on-chain only)</i> · Legit {sc.legitimacy:.0f}/25 · "
                         f"Momentum {sc.momentum:.0f}/20 · Liq {sc.liquidity:.0f}/5")
        if d.blocked:
            lines += ["", "⛔ <b>Fails the bot's safety rules</b>"] + [f"• {escape(t)}" for _, t in d.blocked[:5]]
        elif d.tier == "TRADE":
            lines += ["", f"🟢 <b>Meets trade-alert criteria</b> · {label_text(d.labels)}"]
        elif d.tier == "WATCH":
            lines += ["", "👀 <b>Watchlist-grade</b> · not a confirmed setup"]
        else:
            lines += ["", "⚪ Below the bot's alert threshold"]
        shown = [escape(w) for w in d.warnings[:4]]
        if shown:
            lines += ["⚠️ " + w for w in shown]

    lines.append("")
    if created:
        lines.append(f"🥇 <b>First scan in this group</b> locked in at {fmt_usd(first['mcap'])} mcap by {first_label}")
    else:
        ref = first["mcap"] or 0
        mult = (m.mcap / ref) if ref else 0
        lines.append(f"📌 First scanned by {first_label} {fmt_ago(now - first['ts'])} ago at {fmt_usd(ref)} "
                     f"→ now {fmt_usd(m.mcap)} (<b>{fmt_mult(mult)}</b>)")
    lines += ["", links(m), "<i>Not financial advice. New Solana tokens are extremely risky.</i>"]
    return "\n".join(lines)
