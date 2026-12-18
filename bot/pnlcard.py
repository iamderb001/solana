"""PnL / flex card renderer (Pillow). Original artwork; no third-party images are used.

The card shows performance since a coin was first scanned in a group:
big percentage, current multiple, market cap at scan vs now, who scanned it.
"""
from __future__ import annotations

import io
import os
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
W, H, S = 1600, 900, 2  # output size and supersampling factor

GOLD_LIGHT, GOLD_DARK = (255, 214, 120), (176, 112, 28)
MUTED = (190, 168, 140)


@dataclass
class CardData:
    symbol: str
    caller: str            # who scanned it first
    group: str             # group / chat title
    mult: float            # current mcap / first-scan mcap
    mcap_then: float
    mcap_now: float
    age_seconds: float     # time since first scan
    handle: str = "@AlertBot"
    rugged: bool = False   # liquidity collapsed
    peak: bool = False     # peak card (/pnnl): mult and mcap_now are the highest seen since first scan


AVATAR_PATH = os.path.join(os.path.dirname(FONT_DIR), "avatar.jpg")


@lru_cache(maxsize=4)
def _avatar(px: int) -> Optional[Image.Image]:
    """The round picture that replaces the big coin, or None if assets/avatar.jpg is missing."""
    try:
        im = Image.open(AVATAR_PATH).convert("RGBA").resize((px, px), Image.LANCZOS)
    except (OSError, ValueError):
        return None
    mask = Image.new("L", (px * 4, px * 4), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, px * 4 - 1, px * 4 - 1], fill=255)
    im.putalpha(mask.resize((px, px), Image.LANCZOS))
    return im


def _font(name: str, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(os.path.join(FONT_DIR, name), int(size * S))


def fmt_usd(n: float) -> str:
    if n >= 1e9:
        return f"${n / 1e9:.1f}B"
    if n >= 1e6:
        return f"${n / 1e6:.1f}M"
    if n >= 1e3:
        return f"${n / 1e3:.1f}K"
    return f"${n:,.0f}"


def fmt_ago(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


def fmt_mult(x: float) -> str:
    return f"{x:.1f}x" if x < 10 else f"{x:,.0f}x"


def fmt_pct(mult: float) -> str:
    pct = (mult - 1) * 100
    if abs(pct) < 10:
        return f"{pct:.1f}%"
    return f"{pct:,.0f}%"


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _text_w(draw, text, font, spacing=0.0):
    return draw.textlength(text, font=font) + spacing * S * max(0, len(text) - 1)


def _draw_text(draw, xy, text, font, fill, spacing=0.0, anchor="ls"):
    """Draw text (baseline anchored) with optional letter spacing; anchor 'ls' or 'rs'."""
    x, y = xy
    if anchor == "rs":
        x -= _text_w(draw, text, font, spacing)
    if not spacing:
        draw.text((x, y), text, font=font, fill=fill, anchor="ls")
        return
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill, anchor="ls")
        x += draw.textlength(ch, font=font) + spacing * S


def _fit(draw, text, fontname, start, max_w, min_size=24):
    size = start
    while size > min_size:
        f = _font(fontname, size)
        if draw.textlength(text, font=f) <= max_w * S:
            return f
        size -= 4
    return _font(fontname, min_size)


def _trunc(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _background(up: bool) -> Image.Image:
    w, h = W * S, H * S
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    left, mid, right = ((24, 13, 8), (58, 32, 16), (128, 82, 30)) if up else ((22, 10, 10), (52, 22, 20), (118, 52, 40))
    for x in range(w):
        t = x / (w - 1)
        c = _lerp(left, mid, t / 0.55) if t < 0.55 else _lerp(mid, right, (t - 0.55) / 0.45)
        d.line([(x, 0), (x, h)], fill=c)
    img = img.convert("RGBA")
    # warm glow top-right, dark vignette at the edges
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.55, -h * 0.35, w * 1.15, h * 0.55], fill=(255, 190, 90, 70) if up else (255, 120, 90, 60))
    glow = glow.filter(ImageFilter.GaussianBlur(120 * S))
    img = Image.alpha_composite(img, glow)
    vig = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vig)
    for i in range(60):
        a = int(110 * (1 - i / 60) ** 2)
        vd.rectangle([i * S * 3, i * S * 3, w - i * S * 3, h - i * S * 3], outline=(0, 0, 0, a), width=S * 3)
    return Image.alpha_composite(img, vig)


def _art(img: Image.Image, up: bool) -> Image.Image:
    """Left-hand decoration: glowing coin and warm bokeh lights (decorative only, not data)."""
    w, h = img.size
    rng = random.Random(7)
    bokeh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bokeh)
    for _ in range(46):
        x, y = rng.uniform(0, w * 0.52), rng.uniform(0, h)
        r = rng.uniform(5, 28) * S
        warm = rng.choice([(255, 205, 120), (255, 170, 80), (255, 230, 170)])
        a = int(rng.uniform(28, 120) * (1 - 0.7 * (y / h)))
        bd.ellipse([x - r, y - r, x + r, y + r], fill=(*warm, a))
    img = Image.alpha_composite(img, bokeh.filter(ImageFilter.GaussianBlur(2.2 * S)))

    cx, cy, R = int(w * 0.235), int(h * 0.52), int(250 * S)
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([cx - R * 1.25, cy - R * 1.25, cx + R * 1.25, cy + R * 1.25],
                                 fill=(255, 190, 80, 95) if up else (255, 110, 90, 80))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(70 * S)))

    portrait = _avatar(2 * R)
    if portrait is not None:
        circle = Image.new("L", (2 * R, 2 * R), 0)
        ImageDraw.Draw(circle).ellipse([0, 0, 2 * R - 1, 2 * R - 1], fill=255)
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shadow.paste((0, 0, 0, 120), (cx - R + 14 * S, cy - R + 24 * S), circle)
        img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(18 * S)))
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        layer.paste(portrait, (cx - R, cy - R), portrait)
        ImageDraw.Draw(layer).ellipse([cx - R, cy - R, cx + R, cy + R], outline=(255, 232, 170, 255), width=6 * S)
        return Image.alpha_composite(img, layer)

    # coin body: radial gold gradient
    d = 2 * R
    mask = Image.radial_gradient("L").resize((d, d), Image.BICUBIC)
    light = Image.new("RGB", (d, d), GOLD_LIGHT)
    dark = Image.new("RGB", (d, d), GOLD_DARK)
    body = Image.composite(dark, light, mask).convert("RGBA")
    circle = Image.new("L", (d, d), 0)
    ImageDraw.Draw(circle).ellipse([0, 0, d - 1, d - 1], fill=255)
    coin = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    coin.paste(body, (0, 0), circle)
    cd = ImageDraw.Draw(coin)
    cd.ellipse([0, 0, d - 1, d - 1], outline=(255, 232, 170, 255), width=6 * S)
    inset = int(R * 0.14)
    cd.ellipse([inset, inset, d - 1 - inset, d - 1 - inset], outline=(120, 70, 12, 200), width=4 * S)
    cd.ellipse([inset + 10 * S, inset + 10 * S, d - 1 - inset - 10 * S, d - 1 - inset - 10 * S],
               outline=(255, 235, 180, 90), width=2 * S)
    f = _font("Poppins-Bold.ttf", 300)
    cd.text((R, R + 8 * S), "$", font=f, fill=(104, 58, 8, 235), anchor="mm")
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 120), (cx - R + 14 * S, cy - R + 24 * S), circle)
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(18 * S)))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.paste(coin, (cx - R, cy - R), coin)
    return Image.alpha_composite(img, layer)


def _gradient_text(img: Image.Image, xy, text, font, c1, c2, shadow=True) -> None:
    """Draw baseline-anchored text filled with a vertical gradient c1 -> c2, with a soft shadow."""
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255, anchor="ls")
    bbox = mask.getbbox()
    if not bbox:
        return
    if shadow:
        sh = mask.filter(ImageFilter.GaussianBlur(10 * S))
        black = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        black.paste((0, 0, 0, 150), (6 * S, 10 * S), sh)
        img.alpha_composite(black)
    x0, y0, x1, y1 = bbox
    grad = Image.new("RGB", (w, h))
    gd = ImageDraw.Draw(grad)
    for y in range(y0, y1 + 1):
        gd.line([(0, y), (w, y)], fill=_lerp(c1, c2, (y - y0) / max(1, y1 - y0)))
    img.paste(grad, (0, 0), mask)


def render_card(c: CardData) -> bytes:
    up = c.mult >= 1.0
    img = _art(_background(up), up)
    d = ImageDraw.Draw(img)
    x0, x1 = 868 * S, 1542 * S

    # top row: "SINCE SCAN" pill + bot handle
    pill_font = _font("DejaVuSansMono-Bold.ttf", 25)
    label = "PEAK SINCE SCAN" if c.peak else "SINCE SCAN"
    pw = _text_w(d, label, pill_font, 3) + 52 * S
    d.rounded_rectangle([x0, 176 * S, x0 + pw, 222 * S], radius=23 * S, outline=(235, 215, 190), width=2 * S)
    _draw_text(d, (x0 + 26 * S, 208 * S), label, pill_font, (245, 232, 214), spacing=3)

    hf = _font("Poppins-Medium.ttf", 31)
    handle = _trunc(c.handle, 22)
    hw = d.textlength(handle, font=hf)
    ax = x1 - hw - 52 * S
    d.ellipse([ax, 178 * S, ax + 42 * S, 220 * S], fill=GOLD_LIGHT, outline=(255, 240, 200), width=2 * S)
    d.text((ax + 21 * S, 200 * S), "◎", font=_font("DejaVuSansMono-Bold.ttf", 24), fill=(104, 58, 8), anchor="mm")
    d.text((x1, 208 * S), handle, font=hf, fill=(250, 238, 220), anchor="rs")

    # ticker (left) and caller · group (right); both shrink to fit, never overlap
    ticker = "$" + _trunc(c.symbol.upper().lstrip("$"), 12)
    tf = _fit(d, ticker, "Poppins-Bold.ttf", 60, 250, min_size=34)
    tw = d.textlength(ticker, font=tf) / S
    d.text((x0, 306 * S), ticker, font=tf, fill=(255, 255, 255), anchor="ls")
    avail = (x1 - x0) / S - tw - 40
    caller, group = _trunc(c.caller, 20), (_trunc(c.group, 20) if c.group else "")
    csize, gsize = 40, 30
    while True:
        cf, gf = _font("Poppins-Bold.ttf", csize), _font("Poppins-Medium.ttf", gsize)
        gtxt = f" · {group}" if group else ""
        need = (d.textlength(caller, font=cf) + d.textlength(gtxt, font=gf)) / S
        if need <= avail:
            break
        if csize > 26:
            csize, gsize = csize - 2, gsize - 1
        elif group:
            group = _trunc(group, len(group) - 2) if len(group) > 6 else ""
        elif len(caller) > 5:
            caller = _trunc(caller, len(caller) - 2)
        else:
            break
    gtxt = f" · {group}" if group else ""
    gw = d.textlength(gtxt, font=gf)
    d.text((x1, 304 * S), gtxt, font=gf, fill=(190, 172, 150), anchor="rs")
    d.text((x1 - gw, 304 * S), caller, font=cf, fill=(255, 255, 255), anchor="rs")

    # the big number
    pct = fmt_pct(c.mult)
    pf = _fit(d, pct, "Poppins-Bold.ttf", 300, (x1 - x0) / S + 20)
    c1, c2 = ((255, 255, 255), (255, 214, 176)) if up else ((255, 236, 232), (255, 120, 104))
    _gradient_text(img, (x0 - 8 * S, 560 * S), pct, pf, c1, c2)
    d = ImageDraw.Draw(img)

    # status line
    dot = (255, 213, 74) if up else (255, 96, 84)
    d.ellipse([x0 + 4 * S, 594 * S, x0 + 30 * S, 620 * S], fill=dot)
    mf = _font("DejaVuSansMono-Bold.ttf", 31)
    rf = _font("DejaVuSansMono.ttf", 31)
    x = x0 + 52 * S
    for txt, font, fill in (("peak " if c.peak else "now ", rf, MUTED), (fmt_mult(c.mult), mf, (255, 255, 255)),
                            ("  ·  scanned ", rf, MUTED), (fmt_ago(c.age_seconds), mf, (255, 255, 255)),
                            (" ago", rf, MUTED)):
        d.text((x, 618 * S), txt, font=font, fill=fill, anchor="ls")
        x += d.textlength(txt, font=font)

    # divider + market caps
    d.line([(x0, 672 * S), (x1, 672 * S)], fill=(168, 146, 118), width=2 * S)
    lf = _font("DejaVuSansMono.ttf", 27)
    vf = _font("Poppins-Bold.ttf", 52)
    mid = x0 + 400 * S
    _draw_text(d, (x0, 724 * S), "SCANNED AT", lf, MUTED, spacing=2)
    _draw_text(d, (mid, 724 * S), "PEAK" if c.peak else "NOW", lf, MUTED, spacing=2)
    d.text((x0, 786 * S), fmt_usd(c.mcap_then), font=vf, fill=(255, 255, 255), anchor="ls")
    d.text((mid, 786 * S), fmt_usd(c.mcap_now), font=vf, fill=(255, 255, 255), anchor="ls")

    if c.rugged:
        d.text((x0, 846 * S), "! LIQUIDITY GONE", font=mf, fill=(255, 110, 96), anchor="ls")

    out = img.convert("RGB").resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()
