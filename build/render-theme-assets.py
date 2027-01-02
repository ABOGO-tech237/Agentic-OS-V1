#!/usr/bin/env python3
"""Assets du thème Braise : SVG, PNG et pixmaps xfwm4.

Stdlib seulement. Les PNG ne sont pas versionnés (voir .gitignore) :
le paquet les produit à la construction. Les SVG, eux, sont dans git.
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
import tempfile
import zlib
from pathlib import Path

# Palette Braise. Le rouge vif #FF2A35 ne porte pas de texte blanc :
# le contraste tombe à 3,73:1. Les aplats sous texte blanc sont #D8222B.
BG = (0x0B, 0x0B, 0x0D)
BG_TOP = (0x13, 0x13, 0x16)
SURFACE = (0x14, 0x14, 0x18)
HOVER = (0x1C, 0x1C, 0x21)
TEXT = (0xF5, 0xF4, 0xF3)
MUTED = (0xB0, 0xB0, 0xB7)
BRAND = (0xFF, 0x2A, 0x35)
BRAND_FILL = (0xD8, 0x22, 0x2B)
WHITE = (0xFF, 0xFF, 0xFF)
OK = (0x4F, 0xB2, 0x86)
WARN = (0xE8, 0xA3, 0x3D)
ERR = (0xFF, 0x5A, 0x62)
BORDER = (0x29, 0x29, 0x2D)
INACTIVE_TITLE = (0x10, 0x10, 0x14)

# Contrastes de texte exigés (fond, encre). #FF2A35 n'est pas un fond de texte.
TEXT_PAIRS = (
    ("texte principal sur le fond", TEXT, BG),
    ("texte principal sur une surface", TEXT, SURFACE),
    ("texte principal sur le haut du dégradé", TEXT, BG_TOP),
    ("texte principal sur une ligne survolée", TEXT, HOVER),
    ("texte secondaire sur le fond", MUTED, BG),
    ("texte secondaire sur une surface", MUTED, SURFACE),
    ("texte de bouton principal", BG, TEXT),
    ("blanc sur l'aplat #D8222B", WHITE, BRAND_FILL),
    ("erreur sur le fond", ERR, BG),
    ("erreur sur une surface", ERR, SURFACE),
    ("alerte sur le fond", WARN, BG),
    ("alerte sur une surface", WARN, SURFACE),
    ("succès sur le fond", OK, BG),
    ("succès sur une surface", OK, SURFACE),
    ("rouge de marque en texte sur le fond", BRAND, BG),
    ("rouge de marque en texte sur une surface", BRAND, SURFACE),
)

ASSET_BUDGET = 4 * 1024 * 1024

LOGO_A = 92.0
LOGO_B = 108.0
LOGO_STROKE = 17.0
LOGO_W = 240
LOGO_H = 120
# Écart entre le bout du brin du dessous et le bord du brin du dessus.
LOGO_GAP = 3.6


def lin(channel: float) -> float:
    c = channel / 255.0
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    hi = max(luminance(a), luminance(b))
    lo = min(luminance(a), luminance(b))
    return (hi + 0.05) / (lo + 0.05)


def hx(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def contrast_text(value: float) -> str:
    whole, frac = f"{value:.2f}".split(".")
    return f"{whole},{frac}:1"


def lemniscate(t: float, a: float, b: float) -> tuple[float, float]:
    s = math.sin(t)
    c = math.cos(t)
    den = 1.0 + s * s
    return (a * c / den, b * s * c / den)


def gap_angle(a: float, b: float, stroke: float, gap: float) -> float:
    """Angle où le bout du brin inférieur laisse l'écart demandé."""
    target = stroke / 2.0 + gap
    lo, hi = 0.02, 1.0
    for _ in range(48):
        mid = (lo + hi) / 2.0
        x, y = lemniscate(math.pi / 2.0 + mid, a, b)
        if math.hypot(x, y) < target:
            lo = mid
        else:
            hi = mid
    return hi


def infinity_cmds(a: float, b: float, stroke: float, gap: float, segments: int = 12) -> list[tuple]:
    """Un seul chemin de Bézier. Le passage t=π/2 est coupé (brin du dessous)."""
    g = gap_angle(a, b, stroke, gap)
    t0 = math.pi / 2.0 + g
    t1 = math.pi / 2.0 + 2.0 * math.pi - g
    dt = (t1 - t0) / segments

    def p(t: float) -> tuple[float, float]:
        return lemniscate(t, a, b)

    def d(t: float) -> tuple[float, float]:
        eps = 1e-4
        x0, y0 = p(t - eps)
        x1, y1 = p(t + eps)
        return ((x1 - x0) / (2 * eps), (y1 - y0) / (2 * eps))

    x, y = p(t0)
    cmds: list[tuple] = [("M", x, y)]
    for i in range(segments):
        ta = t0 + i * dt
        tb = ta + dt
        p0 = p(ta)
        p3 = p(tb)
        d0 = d(ta)
        d1 = d(tb)
        p1 = (p0[0] + d0[0] * dt / 3.0, p0[1] + d0[1] * dt / 3.0)
        p2 = (p3[0] - d1[0] * dt / 3.0, p3[1] - d1[1] * dt / 3.0)
        cmds.append(("C", p1[0], p1[1], p2[0], p2[1], p3[0], p3[1]))
    return cmds


def full_infinity_cmds(a: float, b: float, segments: int = 16) -> list[tuple]:
    t0 = 0.0
    t1 = 2.0 * math.pi
    dt = (t1 - t0) / segments

    def p(t: float) -> tuple[float, float]:
        return lemniscate(t, a, b)

    def d(t: float) -> tuple[float, float]:
        eps = 1e-4
        x0, y0 = p(t - eps)
        x1, y1 = p(t + eps)
        return ((x1 - x0) / (2 * eps), (y1 - y0) / (2 * eps))

    x, y = p(t0)
    cmds: list[tuple] = [("M", x, y)]
    for i in range(segments):
        ta = t0 + i * dt
        tb = ta + dt
        p0 = p(ta)
        p3 = p(tb)
        d0 = d(ta)
        d1 = d(tb)
        p1 = (p0[0] + d0[0] * dt / 3.0, p0[1] + d0[1] * dt / 3.0)
        p2 = (p3[0] - d1[0] * dt / 3.0, p3[1] - d1[1] * dt / 3.0)
        cmds.append(("C", p1[0], p1[1], p2[0], p2[1], p3[0], p3[1]))
    cmds.append(("Z",))
    return cmds


def map_cmds(cmds: list[tuple], cx: float, cy: float, scale: float = 1.0) -> list[tuple]:
    out: list[tuple] = []
    for cmd in cmds:
        op = cmd[0]
        if op == "Z":
            out.append(("Z",))
            continue
        nums: list[float] = []
        for i in range(1, len(cmd), 2):
            x = cx + cmd[i] * scale
            y = cy - cmd[i + 1] * scale
            nums.extend((x, y))
        out.append((op, *nums))
    return out


def fmt_num(n: float) -> str:
    s = f"{n:.2f}"
    if s.startswith("-0.00"):
        return "0.00"
    return s


def cmds_to_d(cmds: list[tuple]) -> str:
    parts: list[str] = []
    for cmd in cmds:
        op = cmd[0]
        if op == "Z":
            parts.append("Z")
            continue
        nums = " ".join(fmt_num(n) for n in cmd[1:])
        parts.append(f"{op} {nums}")
    return " ".join(parts)


# Lettrage géométrique d'origine (pas une police). y vers le bas, corps de 32.
# Chaque entrée : largeur, liste de chemins en commandes.
def parse_paths(specs: list[str]) -> list[list[tuple]]:
    paths: list[list[tuple]] = []
    for spec in specs:
        cmds: list[tuple] = []
        tokens = spec.split()
        i = 0
        while i < len(tokens):
            op = tokens[i]
            i += 1
            if op == "Z":
                cmds.append(("Z",))
                continue
            count = {"M": 2, "L": 2, "C": 6}[op]
            nums = tuple(float(tokens[i + k]) for k in range(count))
            i += count
            cmds.append((op, *nums))
        paths.append(cmds)
    return paths


LETTERS: dict[str, tuple[float, list[list[tuple]]]] = {}


def _letter(ch: str, width: float, specs: list[str]) -> None:
    LETTERS[ch] = (width, parse_paths(specs))


_letter("A", 26, ["M 2 32 L 13 1 L 24 32", "M 7.5 21 L 18.5 21"])
_letter(
    "g",
    22,
    [
        "M 18 16 C 18 5 4 5 4 16 C 4 27 18 27 18 16",
        "M 18 16 L 18 36 C 18 44 7 44 7 36",
    ],
)
_letter(
    "e",
    22,
    [
        "M 18 16 C 18 27 4 28 4 16 C 4 4 18 5 18 14",
        "M 4.5 16 L 18 16",
    ],
)
_letter("n", 24, ["M 4 32 L 4 15 C 4 4 20 4 20 15 L 20 32"])
_letter(
    "t",
    16,
    ["M 8 1 L 8 26 C 8 34 16 34 16 26", "M 2 12 L 14 12"],
)
_letter("i", 8, ["M 4 13 L 4 32", "M 4 2 L 4 6"])
_letter("c", 20, ["M 17 9 C 12 3 3 5 3 16 C 3 27 12 29 17 23"])
_letter(
    "O",
    26,
    ["M 13 2 C 24 2 24 30 13 30 C 2 30 2 2 13 2 Z"],
)
_letter(
    "S",
    20,
    ["M 16 8 C 12 2 3 3 3 11 C 3 17 17 15 17 22 C 17 30 5 31 3 25"],
)

WORD = "Agentic OS"
LETTER_GAP = 3.2
WORD_STROKE = 4.8
WORD_TOP = 42.0


def word_paths(origin_x: float, origin_y: float) -> list[list[tuple]]:
    paths: list[list[tuple]] = []
    x = origin_x
    for ch in WORD:
        if ch == " ":
            x += 12.0
            continue
        width, letter = LETTERS[ch]
        for cmds in letter:
            moved: list[tuple] = []
            for cmd in cmds:
                if cmd[0] == "Z":
                    moved.append(("Z",))
                    continue
                nums: list[float] = []
                for i in range(1, len(cmd), 2):
                    nums.extend((x + cmd[i], origin_y + cmd[i + 1]))
                moved.append((cmd[0], *nums))
            paths.append(moved)
        x += width + LETTER_GAP
    return paths


def _word_width() -> float:
    total = 0.0
    prev_glyph = False
    for ch in WORD:
        if ch == " ":
            total += 12.0
            prev_glyph = False
            continue
        if prev_glyph:
            total += LETTER_GAP
        total += LETTERS[ch][0]
        prev_glyph = True
    return total


def svg_header(w: int, h: int) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w}" height="{h}">\n'
    )


def gradient_brand(x1: float, x2: float) -> str:
    return (
        f'  <linearGradient id="braise" gradientUnits="userSpaceOnUse" '
        f'x1="{fmt_num(x1)}" y1="0" x2="{fmt_num(x2)}" y2="0">\n'
        '    <stop offset="0" stop-color="#FF2A35"/>\n'
        '    <stop offset="1" stop-color="#D8222B"/>\n'
        "  </linearGradient>\n"
    )


def symbol_svg() -> str:
    cmds = map_cmds(infinity_cmds(LOGO_A, LOGO_B, LOGO_STROKE, LOGO_GAP), 120, 60)
    d = cmds_to_d(cmds)
    return (
        svg_header(LOGO_W, LOGO_H)
        + "  <title>Symbole Agentic OS</title>\n"
        + "  <defs>\n"
        + gradient_brand(24, 216)
        + "  </defs>\n"
        + f'  <path d="{d}" fill="none" stroke="url(#braise)" '
        + f'stroke-width="{fmt_num(LOGO_STROKE)}" stroke-linecap="butt" '
        + 'stroke-linejoin="miter" stroke-miterlimit="2"/>\n'
        + "</svg>\n"
    )


def lockup_svg() -> str:
    text_x = 262.0
    width = int(math.ceil(text_x + _word_width() + 8))
    cmds = map_cmds(infinity_cmds(LOGO_A, LOGO_B, LOGO_STROKE, LOGO_GAP), 120, 60)
    parts = [
        svg_header(width, LOGO_H),
        "  <title>Agentic OS</title>\n",
        "  <defs>\n",
        gradient_brand(24, 216),
        "  </defs>\n",
        f'  <path d="{cmds_to_d(cmds)}" fill="none" stroke="url(#braise)" '
        f'stroke-width="{fmt_num(LOGO_STROKE)}" stroke-linecap="butt" '
        'stroke-linejoin="miter" stroke-miterlimit="2"/>\n',
    ]
    for path in word_paths(text_x, WORD_TOP):
        parts.append(
            f'  <path d="{cmds_to_d(path)}" fill="none" stroke="#F5F4F3" '
            f'stroke-width="{fmt_num(WORD_STROKE)}" stroke-linecap="butt" '
            'stroke-linejoin="miter" stroke-miterlimit="2"/>\n'
        )
    parts.append("</svg>\n")
    return "".join(parts)


def wallpaper_svg() -> str:
    w, h = 1920, 1080
    cx, cy = 960.0, 540.0
    main = map_cmds(
        infinity_cmds(520, 610, 52, 14),
        cx,
        cy,
    )
    thin_a = map_cmds(full_infinity_cmds(700, 821), cx, cy)
    thin_b = map_cmds(full_infinity_cmds(860, 1009), cx, cy)
    return (
        svg_header(w, h)
        + "  <title>Fond Agentic OS</title>\n"
        + "  <defs>\n"
        + '    <linearGradient id="fond" gradientUnits="userSpaceOnUse" '
        + 'x1="0" y1="0" x2="0" y2="1080">\n'
        + '      <stop offset="0" stop-color="#131316"/>\n'
        + '      <stop offset="1" stop-color="#0B0B0D"/>\n'
        + "    </linearGradient>\n"
        + '    <linearGradient id="braise" gradientUnits="userSpaceOnUse" '
        + 'x1="280" y1="0" x2="1640" y2="0">\n'
        + '      <stop offset="0" stop-color="#FF2A35"/>\n'
        + '      <stop offset="1" stop-color="#D8222B"/>\n'
        + "    </linearGradient>\n"
        + "  </defs>\n"
        + '  <rect width="1920" height="1080" fill="url(#fond)"/>\n'
        + f'  <path d="{cmds_to_d(thin_b)}" fill="none" stroke="#FF2A35" '
        + 'stroke-width="1.1" stroke-linecap="butt" opacity="0.09"/>\n'
        + f'  <path d="{cmds_to_d(thin_a)}" fill="none" stroke="#FF2A35" '
        + 'stroke-width="1.5" stroke-linecap="butt" opacity="0.14"/>\n'
        + f'  <path d="{cmds_to_d(main)}" fill="none" stroke="url(#braise)" '
        + 'stroke-width="52" stroke-linecap="butt" stroke-linejoin="miter" '
        + 'opacity="0.26"/>\n'
        + "</svg>\n"
    )


def lockup_viewbox() -> tuple[int, int]:
    text = lockup_svg()
    # viewBox="0 0 W H"
    start = text.index('viewBox="0 0 ') + len('viewBox="0 0 ')
    end = text.index('"', start)
    w, h = end and text[start:end].split()
    return int(w), int(h)


# --- Tracé -----------------------------------------------------------------


def flatten(cmds: list[tuple], steps: int = 8) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []

    def add(p: tuple[float, float]) -> None:
        if not pts or abs(pts[-1][0] - p[0]) > 0.01 or abs(pts[-1][1] - p[1]) > 0.01:
            pts.append(p)

    current: tuple[float, float] | None = None
    start: tuple[float, float] | None = None
    for cmd in cmds:
        op = cmd[0]
        if op == "M":
            current = (cmd[1], cmd[2])
            start = current
            add(current)
        elif op == "L":
            assert current is not None
            nxt = (cmd[1], cmd[2])
            for i in range(1, steps + 1):
                t = i / steps
                add((current[0] + (nxt[0] - current[0]) * t, current[1] + (nxt[1] - current[1]) * t))
            current = nxt
        elif op == "C":
            assert current is not None
            p0 = current
            p1 = (cmd[1], cmd[2])
            p2 = (cmd[3], cmd[4])
            p3 = (cmd[5], cmd[6])
            n = steps * 2
            for i in range(1, n + 1):
                t = i / n
                u = 1 - t
                x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
                y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
                add((x, y))
            current = p3
        elif op == "Z":
            if current is not None and start is not None:
                nxt = start
                for i in range(1, steps + 1):
                    t = i / steps
                    add((current[0] + (nxt[0] - current[0]) * t, current[1] + (nxt[1] - current[1]) * t))
                current = start
        else:
            raise ValueError(op)
    return pts


def paint_stroke(
    buf: bytearray,
    width: int,
    height: int,
    channels: int,
    pts: list[tuple[float, float]],
    radius: float,
    color_at,
    alpha: float,
) -> None:
    """Trait lisse à bouts droits. La couverture est un maximum."""
    if len(pts) < 2 or alpha <= 0:
        return
    cover = bytearray(width * height)
    rpad = radius + 1.5
    closed_path = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1.5
    gx0, gy0, gx1, gy1 = width, height, 0, 0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx = x1 - x0
        dy = y1 - y0
        length = math.hypot(dx, dy)
        if length < 1e-6:
            continue
        minx = max(0, int(min(x0, x1) - rpad))
        maxx = min(width - 1, int(max(x0, x1) + rpad))
        miny = max(0, int(min(y0, y1) - rpad))
        maxy = min(height - 1, int(max(y0, y1) + rpad))
        inv = 1.0 / (length * length)
        for y in range(miny, maxy + 1):
            py = y + 0.5
            row = y * width
            for x in range(minx, maxx + 1):
                px = x + 0.5
                vx = px - x0
                vy = py - y0
                t = (vx * dx + vy * dy) * inv
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                qx = x0 + t * dx
                qy = y0 + t * dy
                dist = math.hypot(px - qx, py - qy)
                cov = rpad - dist
                if cov <= 0:
                    continue
                if cov > 1:
                    cov = 1.0
                iv = int(cov * 255)
                idx = row + x
                if iv > cover[idx]:
                    cover[idx] = iv
        if minx < gx0:
            gx0 = minx
        if miny < gy0:
            gy0 = miny
        if maxx > gx1:
            gx1 = maxx
        if maxy > gy1:
            gy1 = maxy
    if gx1 < gx0:
        return
    if not closed_path:
        _cut_caps(cover, width, height, pts, radius)
    for y in range(gy0, gy1 + 1):
        row = y * width
        for x in range(gx0, gx1 + 1):
            iv = cover[row + x]
            if iv == 0:
                continue
            cr, cg, cb = color_at(x + 0.5, y + 0.5)
            a = alpha * (iv / 255.0)
            inv_a = 1.0 - a
            off = (row + x) * channels
            buf[off] = int(buf[off] * inv_a + cr * a)
            buf[off + 1] = int(buf[off + 1] * inv_a + cg * a)
            buf[off + 2] = int(buf[off + 2] * inv_a + cb * a)
            if channels == 4:
                buf[off + 3] = int(buf[off + 3] * inv_a + 255 * a)


def _cut_caps(cover: bytearray, width: int, height: int, pts: list[tuple[float, float]], radius: float) -> None:
    """Enlève le disque qui dépasse chaque bout, sans toucher l'autre brin."""
    _cut_one_cap(cover, width, height, pts, 0, radius)
    _cut_one_cap(cover, width, height, pts, len(pts) - 1, radius)


def _cut_one_cap(
    cover: bytearray,
    width: int,
    height: int,
    pts: list[tuple[float, float]],
    index: int,
    radius: float,
) -> None:
    end = pts[index]
    other = pts[1] if index == 0 else pts[-2]
    dx = end[0] - other[0]
    dy = end[1] - other[1]
    norm = math.hypot(dx, dy) or 1.0
    dx /= norm
    dy /= norm
    pad = int(radius + 2)
    minx = max(0, int(end[0]) - pad)
    maxx = min(width - 1, int(end[0]) + pad)
    miny = max(0, int(end[1]) - pad)
    maxy = min(height - 1, int(end[1]) + pad)
    for y in range(miny, maxy + 1):
        row = y * width
        for x in range(minx, maxx + 1):
            vx = (x + 0.5) - end[0]
            vy = (y + 0.5) - end[1]
            if vx * dx + vy * dy <= 0.35:
                continue
            dist_end = math.hypot(vx, vy)
            if dist_end > radius + 1.6:
                continue
            closest = dist_end
            for px, py in pts:
                d = math.hypot((x + 0.5) - px, (y + 0.5) - py)
                if d < closest:
                    closest = d
                    if closest + 0.8 < dist_end:
                        break
            if dist_end <= closest + 0.8:
                over = vx * dx + vy * dy
                if over >= 1.25:
                    cover[row + x] = 0
                else:
                    cover[row + x] = int(cover[row + x] * (1.0 - over / 1.25))


def brand_at(x: float, _y: float, x0: float, x1: float) -> tuple[int, int, int]:
    if x1 == x0:
        t = 0.0
    else:
        t = (x - x0) / (x1 - x0)
    if t < 0:
        t = 0.0
    elif t > 1:
        t = 1.0
    return tuple(int(BRAND[i] * (1 - t) + BRAND_FILL[i] * t) for i in range(3))  # type: ignore[return-value]


def solid(rgb: tuple[int, int, int]):
    def fn(_x: float, _y: float) -> tuple[int, int, int]:
        return rgb

    return fn


def new_buffer(w: int, h: int, channels: int, fill: tuple[int, ...] | None) -> bytearray:
    if fill is None:
        return bytearray(w * h * channels)
    if channels == 3:
        row = bytes(fill) * w
    else:
        row = bytes(fill) * w
    return bytearray(row * h)


def fill_vertical_gradient(buf: bytearray, w: int, h: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> None:
    for y in range(h):
        t = y / (h - 1) if h > 1 else 0.0
        rgb = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        row = bytes(rgb) * w
        start = y * w * 3
        buf[start : start + w * 3] = row


def render_symbol(scale: int = 1) -> tuple[bytearray, int, int]:
    w, h = LOGO_W * scale, LOGO_H * scale
    buf = new_buffer(w, h, 4, (0, 0, 0, 0))
    cmds = map_cmds(
        infinity_cmds(LOGO_A, LOGO_B, LOGO_STROKE, LOGO_GAP),
        120 * scale,
        60 * scale,
        scale,
    )
    pts = flatten(cmds, 6)
    paint_stroke(
        buf,
        w,
        h,
        4,
        pts,
        LOGO_STROKE * scale / 2.0,
        lambda x, y: brand_at(x, y, 24 * scale, 216 * scale),
        1.0,
    )
    return buf, w, h


def render_lockup(scale: int = 2) -> tuple[bytearray, int, int]:
    base_w, base_h = lockup_viewbox()
    w, h = base_w * scale, base_h * scale
    buf = new_buffer(w, h, 4, (0, 0, 0, 0))
    cmds = map_cmds(
        infinity_cmds(LOGO_A, LOGO_B, LOGO_STROKE, LOGO_GAP),
        120 * scale,
        60 * scale,
        scale,
    )
    paint_stroke(
        buf,
        w,
        h,
        4,
        flatten(cmds, 6),
        LOGO_STROKE * scale / 2.0,
        lambda x, y: brand_at(x, y, 24 * scale, 216 * scale),
        1.0,
    )
    for path in _scaled_word(scale):
        paint_stroke(
            buf,
            w,
            h,
            4,
            flatten(path, 4),
            WORD_STROKE * scale / 2.0,
            solid(TEXT),
            1.0,
        )
    return buf, w, h


def _scaled_word(scale: int) -> list[list[tuple]]:
    paths = []
    for path in word_paths(262.0, WORD_TOP):
        scaled = []
        for cmd in path:
            if cmd[0] == "Z":
                scaled.append(("Z",))
                continue
            nums = []
            for i in range(1, len(cmd), 2):
                nums.extend((cmd[i] * scale, cmd[i + 1] * scale))
            scaled.append((cmd[0], *nums))
        paths.append(scaled)
    return paths


def render_wallpaper(w: int, h: int) -> tuple[bytearray, int, int]:
    sx = w / 1920.0
    sy = h / 1080.0
    scale = min(sx, sy)
    buf = new_buffer(w, h, 3, BG)
    fill_vertical_gradient(buf, w, h, BG_TOP, BG)
    cx, cy = 960 * sx, 540 * sy
    # Deux courbes fines, puis la boucle épaisse.
    thin = (
        (860, 1009, 1.1, 0.09),
        (700, 821, 1.5, 0.14),
    )
    steps = max(6, int(10 * scale))
    for a, b, stroke, alpha in thin:
        cmds = map_cmds(full_infinity_cmds(a, b), cx, cy, scale)
        paint_stroke(
            buf, w, h, 3, flatten(cmds, steps), stroke * scale / 2.0, solid(BRAND), alpha
        )
    main = map_cmds(infinity_cmds(520, 610, 52, 14), cx, cy, scale)
    paint_stroke(
        buf,
        w,
        h,
        3,
        flatten(main, steps),
        52 * scale / 2.0,
        lambda x, y: brand_at(x, y, 280 * sx, 1640 * sx),
        0.26,
    )
    return buf, w, h


def render_desktop_preview() -> tuple[bytearray, int, int]:
    w, h = 1280, 800
    buf, _, _ = render_wallpaper(w, h)
    # Panneau bas, pleine surface, sans dock.
    panel_h = 32
    for y in range(h - panel_h, h):
        start = y * w * 3
        buf[start : start + w * 3] = bytes(SURFACE) * w
    # Fenêtre.
    ww, wh = 560, 340
    x0 = (w - ww) // 2
    y0 = 150
    red = BRAND
    title_h = 28
    for y in range(y0, y0 + wh):
        for x in range(x0, x0 + ww):
            edge = x < x0 + 2 or x >= x0 + ww - 2 or y < y0 + 2 or y >= y0 + wh - 2
            if edge:
                rgb = red
            elif y < y0 + title_h:
                rgb = SURFACE
            else:
                rgb = BG
            off = (y * w + x) * 3
            buf[off : off + 3] = bytes(rgb)
    return buf, w, h


def render_welcome() -> tuple[bytearray, int, int]:
    """Logo officiel pour fond sombre, centre sur un fond uni #141418."""
    w, h = 640, 240
    buf = new_buffer(w, h, 3, WELCOME_BG)
    logo, lw, lh = decode_png_rgba(packaging_root() / "usr/share/agentic-os/agentic-os-logo-sombre.png")
    bg = tuple(logo[0:3])
    pts = [
        (x, y)
        for y in range(lh)
        for x in range(lw)
        if max(abs(logo[(y * lw + x) * 4 + c] - bg[c]) for c in range(3)) > 6
    ]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts) + 1
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts) + 1
    dw, dh = x1 - x0, y1 - y0
    k = min(w * (1 - 2 * WELCOME_MARGIN) / dw, h * (1 - 2 * WELCOME_MARGIN) / dh)
    tw, th = max(1, round(dw * k)), max(1, round(dh * k))
    ox, oy = (w - tw) // 2, (h - th) // 2
    # Moyenne de l'aire source de chaque pixel cible : reduction lisse sans crenelage.
    for y in range(th):
        sy0, sy1 = y0 + y / k, y0 + (y + 1) / k
        for x in range(tw):
            sx0, sx1 = x0 + x / k, x0 + (x + 1) / k
            acc = [0.0, 0.0, 0.0]
            area = 0.0
            for sy in range(int(sy0), min(lh, int(sy1 - 1e-9) + 1)):
                wy = min(sy1, sy + 1) - max(sy0, sy)
                if wy <= 0:
                    continue
                for sx in range(int(sx0), min(lw, int(sx1 - 1e-9) + 1)):
                    wx = min(sx1, sx + 1) - max(sx0, sx)
                    if wx <= 0:
                        continue
                    wgt = wx * wy
                    i = (sy * lw + sx) * 4
                    for c in range(3):
                        acc[c] += logo[i + c] * wgt
                    area += wgt
            off = ((oy + y) * w + ox + x) * 3
            for c in range(3):
                # Le fond du PNG officiel (#0B0B0D) est ramene a #141418 pour un fond uni.
                v = acc[c] / area + (WELCOME_BG[c] - bg[c])
                buf[off + c] = max(0, min(255, round(v)))
    return buf, w, h


WELCOME_MARGIN = 0.12
WELCOME_BG = (0x14, 0x14, 0x18)


def welcome_errors(buf: bytearray, w: int, h: int) -> list[str]:
    """Fond uni #141418 sur le pourtour et dessin aux proportions du logo officiel."""
    errors = []
    px = lambda x, y: tuple(buf[(y * w + x) * 3 : (y * w + x) * 3 + 3])
    border = [px(x, y) for x in range(w) for y in (0, h - 1)] + [px(x, y) for y in range(h) for x in (0, w - 1)]
    if any(p != tuple(WELCOME_BG) for p in border):
        errors.append("welcome Calamares : le pourtour n'est pas uni #141418")
    pts = [(x, y) for y in range(h) for x in range(w) if max(abs(px(x, y)[c] - WELCOME_BG[c]) for c in range(3)) > 12]
    if not pts:
        return errors + ["welcome Calamares : logo absent"]
    ratio = (max(p[0] for p in pts) - min(p[0] for p in pts) + 1) / (max(p[1] for p in pts) - min(p[1] for p in pts) + 1)
    logo, lw, lh = decode_png_rgba(packaging_root() / "usr/share/agentic-os/agentic-os-logo-sombre.png")
    lbg = tuple(logo[0:3])
    lp = [(x, y) for y in range(lh) for x in range(lw) if max(abs(logo[(y * lw + x) * 4 + c] - lbg[c]) for c in range(3)) > 6]
    ref = (max(p[0] for p in lp) - min(p[0] for p in lp) + 1) / (max(p[1] for p in lp) - min(p[1] for p in lp) + 1)
    if abs(ratio - ref) > 0.05:
        errors.append(f"welcome Calamares : rapport largeur/hauteur {ratio:.3f} au lieu de {ref:.3f} (logo officiel)")
    return errors


def _box_downscale_rgba(buf: bytearray, w: int, h: int, factor: int) -> tuple[bytearray, int, int]:
    """Moyenne par blocs factor x factor, en alpha premultiplie pour eviter les franges sombres."""
    ow, oh = w // factor, h // factor
    out = bytearray(ow * oh * 4)
    n = factor * factor
    for oy in range(oh):
        for ox in range(ow):
            sa = sr = sg = sb = 0
            for y in range(oy * factor, (oy + 1) * factor):
                row = (y * w + ox * factor) * 4
                for x in range(factor):
                    i = row + x * 4
                    a = buf[i + 3]
                    sa += a
                    sr += buf[i] * a
                    sg += buf[i + 1] * a
                    sb += buf[i + 2] * a
            o = (oy * ow + ox) * 4
            if sa:
                out[o] = min(255, round(sr / sa))
                out[o + 1] = min(255, round(sg / sa))
                out[o + 2] = min(255, round(sb / sa))
            out[o + 3] = round(sa / n)
    return out, ow, oh


def decode_png_rgba(path: Path) -> tuple[bytearray, int, int]:
    """Lecture d'un PNG 8 bits RGBA ou RGB non entrelace, rendu en RGBA (stdlib seulement)."""
    data = path.read_bytes()
    if data[:8] != bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]):
        raise ValueError(f"PNG attendu : {path}")
    pos = 8
    idat = bytearray()
    w = h = 0
    while pos < len(data):
        ln, tag = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + ln]
        if tag == b"IHDR":
            w, h, depth, ctype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or ctype not in (2, 6) or interlace != 0:
                raise ValueError(f"PNG RGBA ou RGB 8 bits non entrelace attendu : {path}")
            bpp = 4 if ctype == 6 else 3
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
        pos += 12 + ln
    raw = zlib.decompress(bytes(idat))
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p0 = 0
    for y in range(h):
        f = raw[p0]
        line = bytearray(raw[p0 + 1 : p0 + 1 + stride])
        p0 += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 0xFF
            elif f == 2:
                line[i] = (line[i] + b) & 0xFF
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif f == 4:
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        out[y * stride : (y + 1) * stride] = line
        prev = line
    if bpp == 3:
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            rgba[i * 4 : i * 4 + 3] = out[i * 3 : i * 3 + 3]
            rgba[i * 4 + 3] = 255
        out = rgba
    return out, w, h


def official_symbol() -> tuple[bytearray, int, int]:
    """Symbole officiel livre dans le theme (export PNG de agentic-os-symbole.svg)."""
    return decode_png_rgba(packaging_root() / "usr/share/agentic-os/symbole.png")


SQUARE_LOGO_MARGIN = 0.06
SQUARE_LOGO_SUPERSAMPLE = 4


def render_square_logo(size: int = 256) -> tuple[bytearray, int, int]:
    """Symbole officiel entier (240x120), centre dans un carre transparent.

    Le symbole est rendu a une echelle entiere puis reduit par moyenne de blocs :
    colle a l'echelle 1 dans un carre de 128 px, il debordait et ses boucles etaient coupees.
    """
    ss = SQUARE_LOGO_SUPERSAMPLE
    big = size * ss
    mark, mw, mh = official_symbol()
    xs = [x for y in range(mh) for x in range(mw) if mark[(y * mw + x) * 4 + 3]]
    ys = [y for y in range(mh) for x in range(mw) if mark[(y * mw + x) * 4 + 3]]
    x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    dw, dh = x1 - x0, y1 - y0
    target_w = big * (1 - 2 * SQUARE_LOGO_MARGIN)
    k = target_w / dw
    tw, th = max(1, round(dw * k)), max(1, round(dh * k))
    ox, oy = (big - tw) // 2, (big - th) // 2
    canvas = new_buffer(big, big, 4, (0, 0, 0, 0))
    # Reechantillonnage bilineaire en alpha premultiplie.
    for y in range(th):
        sy = y0 + (y + 0.5) / k - 0.5
        iy = math.floor(sy)
        fy = sy - iy
        for x in range(tw):
            sx = x0 + (x + 0.5) / k - 0.5
            ix = math.floor(sx)
            fx = sx - ix
            acc = [0.0, 0.0, 0.0, 0.0]
            for ddy, wy in ((0, 1 - fy), (1, fy)):
                yy = min(max(iy + ddy, 0), mh - 1)
                for ddx, wx in ((0, 1 - fx), (1, fx)):
                    xx = min(max(ix + ddx, 0), mw - 1)
                    wgt = wx * wy
                    if wgt == 0:
                        continue
                    i = (yy * mw + xx) * 4
                    a = mark[i + 3]
                    acc[3] += a * wgt
                    acc[0] += mark[i] * a * wgt
                    acc[1] += mark[i + 1] * a * wgt
                    acc[2] += mark[i + 2] * a * wgt
            o = ((oy + y) * big + ox + x) * 4
            if acc[3] > 0:
                for c in range(3):
                    canvas[o + c] = min(255, round(acc[c] / acc[3]))
            canvas[o + 3] = min(255, round(acc[3]))
    return _box_downscale_rgba(canvas, big, big, ss)


def square_logo_errors(buf: bytearray, size: int) -> list[str]:
    """Bords transparents et proportions du symbole officiel (viewBox 240x120, soit 2:1)."""
    errors = []
    alpha = lambda x, y: buf[(y * size + x) * 4 + 3]
    edges = (
        [alpha(x, 0) for x in range(size)]
        + [alpha(x, size - 1) for x in range(size)]
        + [alpha(0, y) for y in range(size)]
        + [alpha(size - 1, y) for y in range(size)]
    )
    if any(edges):
        errors.append("logo Calamares : pixels opaques sur le bord du carre")
    pts = [(x, y) for y in range(size) for x in range(size) if alpha(x, y) > 8]
    if not pts:
        return errors + ["logo Calamares : dessin absent"]
    w = max(p[0] for p in pts) - min(p[0] for p in pts) + 1
    h = max(p[1] for p in pts) - min(p[1] for p in pts) + 1
    ratio = w / h
    mark, mw, mh = official_symbol()
    pts = [(x, y) for y in range(mh) for x in range(mw) if mark[(y * mw + x) * 4 + 3] > 8]
    ow = max(p[0] for p in pts) - min(p[0] for p in pts) + 1
    oh = max(p[1] for p in pts) - min(p[1] for p in pts) + 1
    ref = ow / oh
    if abs(ratio - ref) > 0.05:
        errors.append(f"logo Calamares : rapport largeur/hauteur {ratio:.3f} au lieu de {ref:.3f} (symbole officiel)")
    return errors


# --- PNG / XPM -------------------------------------------------------------


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png(buf: bytearray, w: int, h: int, channels: int) -> bytes:
    if channels not in (3, 4):
        raise ValueError(channels)
    color_type = 2 if channels == 3 else 6
    raw = bytearray()
    stride = w * channels
    prev = bytearray(stride)
    for y in range(h):
        row = buf[y * stride : (y + 1) * stride]
        # Filtre Up : les dégradés verticaux se compressent.
        filtered = bytearray(stride)
        for i, value in enumerate(row):
            filtered[i] = (value - prev[i]) & 0xFF
        raw.append(2)
        raw.extend(filtered)
        prev = bytearray(row)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + _chunk(b"IEND", b"")
    )


def write_png(path: Path, buf: bytearray, w: int, h: int, channels: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_png(buf, w, h, channels))


TITLE_H = 22
CORNER = 8
BORDER_PX = 2


def _blank(w: int, h: int, color: str) -> list[list[str]]:
    return [[color for _ in range(w)] for _ in range(h)]


def _round_mask(w: int, h: int, radius: int, corners: str) -> list[list[bool]]:
    keep = [[True for _ in range(w)] for _ in range(h)]
    if radius <= 0:
        return keep
    centers = {
        "tl": (radius - 0.5, radius - 0.5),
        "tr": (w - radius - 0.5, radius - 0.5),
        "bl": (radius - 0.5, h - radius - 0.5),
        "br": (w - radius - 0.5, h - radius - 0.5),
    }
    r2 = radius * radius
    for name, (cx, cy) in centers.items():
        if name not in corners:
            continue
        for y in range(h):
            for x in range(w):
                in_box_x = x < radius if "l" in name else x >= w - radius
                in_box_y = y < radius if "t" in name else y >= h - radius
                if not (in_box_x and in_box_y):
                    continue
                if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 > r2:
                    keep[y][x] = False
    return keep


def _xpm(pixels: list[list[str]], palette: dict[str, str]) -> str:
    h = len(pixels)
    w = len(pixels[0])
    colors = [(" ", "None")] + [(k, v) for k, v in palette.items() if k != " "]
    lines = [
        "/* XPM */",
        "static char * image[] = {",
        f'"{w} {h} {len(colors)} 1",',
    ]
    for key, value in colors:
        lines.append(f'"{key} c {value}",')
    for row in pixels:
        lines.append('"' + "".join(row) + '",')
    lines[-1] = lines[-1][:-1]
    lines.append("};")
    lines.append("")
    return "\n".join(lines)


def _frame_pixels(w: int, h: int, active: bool, corners: str) -> list[list[str]]:
    fill = "s" if active else "i"
    edge = "r" if active else "b"
    pixels = _blank(w, h, fill)
    mask = _round_mask(w, h, 4, corners)
    for y in range(h):
        for x in range(w):
            if not mask[y][x]:
                pixels[y][x] = " "
                continue
            outer = False
            if "l" in corners and x < BORDER_PX:
                outer = True
            if "r" in corners and x >= w - BORDER_PX:
                outer = True
            if "t" in corners and y < BORDER_PX:
                outer = True
            if "b" in corners and y >= h - BORDER_PX:
                outer = True
            # Côtés sans lettre de coin : le bord correspondant est quand même là
            # pour les bandes (left = l, right = r, top = t, bottom = b).
            if corners in {"l", "r", "t", "b"}:
                outer = True
            if outer:
                pixels[y][x] = edge
    return pixels


XPM_PALETTE_ACTIVE = {"s": "#141418", "r": "#FF2A35", "g": "#F5F4F3", "w": "#FFFFFF", "h": "#D8222B", "p": "#1C1C21"}
XPM_PALETTE_INACTIVE = {"i": "#101014", "b": "#29292D", "g": "#B0B0B7", "p": "#1C1C21"}


def _glyph(pixels: list[list[str]], color: str, kind: str) -> None:
    h = len(pixels)
    w = len(pixels[0])
    cx, cy = w // 2, h // 2

    def dot(x: int, y: int) -> None:
        if 0 <= x < w and 0 <= y < h and pixels[y][x] != " ":
            pixels[y][x] = color

    def line(x0: int, y0: int, x1: int, y1: int) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(steps + 1):
            x = int(round(x0 + (x1 - x0) * i / steps))
            y = int(round(y0 + (y1 - y0) * i / steps))
            dot(x, y)
            dot(x + 1, y)
            dot(x, y + 1)

    if kind == "close":
        line(cx - 4, cy - 4, cx + 3, cy + 3)
        line(cx + 3, cy - 4, cx - 4, cy + 3)
    elif kind == "hide":
        line(cx - 5, cy + 3, cx + 4, cy + 3)
    elif kind == "max":
        for x in range(cx - 4, cx + 5):
            dot(x, cy - 4)
            dot(x, cy + 4)
        for y in range(cy - 4, cy + 5):
            dot(cx - 4, y)
            dot(cx + 4, y)
    elif kind == "max-toggled":
        for x in range(cx - 5, cx + 3):
            dot(x, cy - 5)
            dot(x, cy + 1)
        for y in range(cy - 5, cy + 2):
            dot(cx - 5, y)
            dot(cx + 2, y)
        for x in range(cx - 2, cx + 6):
            dot(x, cy - 2)
            dot(x, cy + 4)
        for y in range(cy - 2, cy + 5):
            dot(cx - 2, y)
            dot(cx + 5, y)
    elif kind == "menu":
        for dy in (-4, 0, 4):
            line(cx - 4, cy + dy, cx + 4, cy + dy)
    else:
        raise ValueError(kind)


def write_xfwm(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    # Design Pinto : decorations xfwm4 deja livrees dans tree/, on ne les regenere pas.
    if (dest / "themerc").exists():
        return
    pieces = {
        "top-left": (CORNER, TITLE_H, "tl"),
        "top-right": (CORNER, TITLE_H, "tr"),
        "bottom-left": (CORNER, CORNER, "bl"),
        "bottom-right": (CORNER, CORNER, "br"),
        "left": (BORDER_PX, 8, "l"),
        "right": (BORDER_PX, 8, "r"),
        "bottom": (8, BORDER_PX, "b"),
        "title-1": (4, TITLE_H, "t"),
        "title-2": (2, TITLE_H, "t"),
        "title-3": (1, TITLE_H, "t"),
        "title-4": (2, TITLE_H, "t"),
        "title-5": (4, TITLE_H, "t"),
    }
    for name, (w, h, corners) in pieces.items():
        for state, active in (("active", True), ("inactive", False)):
            pixels = _frame_pixels(w, h, active, corners)
            palette = XPM_PALETTE_ACTIVE if active else XPM_PALETTE_INACTIVE
            (dest / f"{name}-{state}.xpm").write_text(_xpm(pixels, palette), encoding="utf-8")
    buttons = ("close", "hide", "maximize", "maximize-toggled", "menu")
    kinds = {
        "close": "close",
        "hide": "hide",
        "maximize": "max",
        "maximize-toggled": "max-toggled",
        "menu": "menu",
    }
    for name in buttons:
        for state in ("active", "inactive", "prelight", "pressed"):
            active_face = state != "inactive"
            pixels = _frame_pixels(18, TITLE_H, True, "t")
            if name == "close" and state in {"prelight", "pressed"}:
                for y in range(TITLE_H):
                    for x in range(18):
                        if pixels[y][x] == "s":
                            pixels[y][x] = "h"
                glyph = "w"
                palette = XPM_PALETTE_ACTIVE
            elif state in {"prelight", "pressed"} and name != "close":
                for y in range(TITLE_H):
                    for x in range(18):
                        if pixels[y][x] == "s":
                            pixels[y][x] = "p"
                glyph = "g"
                palette = XPM_PALETTE_ACTIVE
            elif active_face:
                glyph = "g"
                palette = XPM_PALETTE_ACTIVE
            else:
                pixels = _frame_pixels(18, TITLE_H, False, "t")
                glyph = "g"
                palette = XPM_PALETTE_INACTIVE
            _glyph(pixels, glyph, kinds[name])
            (dest / f"{name}-{state}.xpm").write_text(_xpm(pixels, palette), encoding="utf-8")


def png_1px(rgb: tuple[int, int, int]) -> bytes:
    buf = bytearray(rgb)
    return encode_png(buf, 1, 1, 3)


# --- Sortie ---------------------------------------------------------------


REPO = Path(__file__).resolve().parents[1]
THEME_SHARE = Path("usr/share")


def source_svgs() -> dict[str, str]:
    return {
        "usr/share/agentic-os/logo-symbol.svg": symbol_svg(),
        "usr/share/agentic-os/logo-lockup.svg": lockup_svg(),
        "usr/share/agentic-os/fonds/braise.svg": wallpaper_svg(),
    }


def packaging_root() -> Path:
    return REPO / "packaging/emperor-themes/tree"


def write_sources() -> None:
    root = packaging_root()
    for rel, text in source_svgs().items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def forbidden_svg(text: str) -> str | None:
    lowered = text.lower()
    for needle in ("<text", "<tspan", "<textpath", "<font", "font-face", "<filter", "fegaussianblur"):
        if needle in lowered:
            return needle
    return None


def render_into(root: Path, include_calamares: bool = False) -> list[Path]:
    written: list[Path] = []

    def put(rel: str, data: bytes) -> None:
        path = root / rel
        # Design Pinto : les fichiers deja livres dans tree/ (fonds, logos) ne sont pas reecrits.
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written.append(path)

    symbol, sw, sh = render_symbol(2)
    put("usr/share/agentic-os/logo-symbol.png", encode_png(symbol, sw, sh, 4))
    lock, lw, lh = render_lockup(2)
    put("usr/share/agentic-os/logo-lockup.png", encode_png(lock, lw, lh, 4))
    # Plymouth : petit logo, fond transparent.
    small, smw, smh = render_symbol(1)
    put("usr/share/plymouth/themes/agentic-braise/logo.png", encode_png(small, smw, smh, 4))
    put("usr/share/plymouth/themes/agentic-braise/surface.png", png_1px(SURFACE))
    put("usr/share/plymouth/themes/agentic-braise/border.png", png_1px(BORDER))
    for tw, th in ((1920, 1080), (3840, 2160)):
        # ds-r3 : fonds livres en JPEG (braise-*.jpg), ne pas regenerer l'ancien PNG.
        # 1920 reste dans backgrounds/agentic-os (fond par defaut) ; 3840 est range dans agentic-os/fonds.
        if any((root / f"{d}/braise-{tw}x{th}.jpg").exists()
               for d in ("usr/share/backgrounds/agentic-os", "usr/share/agentic-os/fonds")):
            continue
        wall, ww, hh = render_wallpaper(tw, th)
        put(
            f"usr/share/backgrounds/agentic-os/braise-{tw}x{th}.png",
            encode_png(wall, ww, hh, 3),
        )
    write_xfwm(root / "usr/share/themes/Agentic-Braise/xfwm4")
    for path in (root / "usr/share/themes/Agentic-Braise/xfwm4").glob("*.xpm"):
        written.append(path)
    if include_calamares:
        logo, size, _ = render_square_logo(256)
        put("usr/share/calamares/branding/agentic/logo.png", encode_png(logo, size, size, 4))
        welcome, ww, hh = render_welcome()
        put("usr/share/calamares/branding/agentic/welcome.png", encode_png(welcome, ww, hh, 3))
    return written


def expected_ratio_lines() -> list[str]:
    lines = []
    for label, fg, bg in TEXT_PAIRS:
        lines.append(f"{label} : {hx(fg)} sur {hx(bg)} = {contrast_text(contrast(fg, bg))}")
    return lines


def check() -> int:
    errors: list[str] = []
    for _label, fg, bg in TEXT_PAIRS:
        ratio = contrast(fg, bg)
        if ratio < 4.5:
            errors.append(f"contraste {ratio:.2f} < 4,5 pour {hx(fg)} sur {hx(bg)}")
    # Le rouge vif ne doit pas servir d'aplat sous texte blanc.
    if contrast(WHITE, BRAND) >= 4.5:
        errors.append("hypothèse fausse : #FFFFFF sur #FF2A35 passe 4,5, revoir la doc")
    root = packaging_root()
    for rel, text in source_svgs().items():
        path = root / rel
        if not path.is_file():
            errors.append(f"SVG absent : {path}")
            continue
        current = path.read_text(encoding="utf-8")
        if current != text:
            errors.append(f"SVG désynchronisé du générateur : {rel}")
        bad = forbidden_svg(current)
        if bad:
            errors.append(f"{rel} contient {bad}")
    required = [
        "usr/share/themes/Agentic-Braise/index.theme",
        "usr/share/themes/Agentic-Braise/gtk-3.0/gtk.css",
        "usr/share/themes/Agentic-Braise/gtk-4.0/gtk.css",
        "usr/share/themes/Agentic-Braise/xfwm4/themerc",
        "usr/share/themes/Agentic/gtk-3.0/gtk.css",
        "usr/share/xfce4/terminal/colorschemes/agentic-braise.theme",
        "usr/share/plymouth/themes/agentic-braise/agentic-braise.plymouth",
        "usr/share/plymouth/themes/agentic-braise/agentic-braise.script",
        "usr/libexec/agentic-os/apply-braise-theme",
    ]
    for rel in required:
        if not (root / rel).is_file():
            errors.append(f"fichier de thème absent : {rel}")
    doc = REPO / "docs/theme.md"
    if not doc.is_file():
        errors.append("docs/theme.md absent")
    else:
        body = doc.read_text(encoding="utf-8")
        for line in expected_ratio_lines():
            if line not in body:
                errors.append(f"docs/theme.md ne cite pas : {line}")
    with tempfile.TemporaryDirectory() as tmp:
        paths = render_into(Path(tmp))
        total = 0
        for rel, text in source_svgs().items():
            total += len(text.encode("utf-8"))
        for path in paths:
            total += path.stat().st_size
        print(f"poids des assets rendus : {total} octets")
        if total > ASSET_BUDGET:
            errors.append(f"assets {total} octets > {ASSET_BUDGET}")
        logo, size, _ = render_square_logo(256)
        for item in square_logo_errors(logo, size):
            errors.append(item)
        welcome, ww, wh = render_welcome()
        for item in welcome_errors(welcome, ww, wh):
            errors.append(item)
        # Un SVG avec <text> doit être refusé.
        if forbidden_svg('<svg><text x="0">x</text></svg>') is None:
            errors.append("le contrôle <text> ne voit pas la balise")
    theme_doc_ok = not any(item.startswith("docs/theme.md") for item in errors)
    for line in expected_ratio_lines():
        print(line)
    if errors:
        for item in errors:
            print(f"ECHEC {item}", file=sys.stderr)
        return 1
    if not theme_doc_ok:
        return 1
    print("thème Braise : OK")
    return 0


def preview(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    symbol, w, h = render_symbol(4)
    write_png(dest / "logo-symbole.png", symbol, w, h, 4)
    lock, w, h = render_lockup(3)
    write_png(dest / "logo-complet.png", lock, w, h, 4)
    wall, w, h = render_wallpaper(1920, 1080)
    write_png(dest / "fond-1920x1080.png", wall, w, h, 3)
    desk, w, h = render_desktop_preview()
    write_png(dest / "bureau-apercu.png", desk, w, h, 3)
    welcome, w, h = render_welcome()
    write_png(dest / "calamares-welcome.png", welcome, w, h, 3)
    print(f"aperçus écrits dans {dest}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write-sources", action="store_true")
    parser.add_argument("--into", type=Path)
    parser.add_argument("--calamares", type=Path)
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    if args.write_sources:
        write_sources()
    if args.into:
        render_into(args.into)
    if args.calamares:
        logo, size, _ = render_square_logo(256)
        write_png(args.calamares / "logo.png", logo, size, size, 4)
        welcome, w, h = render_welcome()
        write_png(args.calamares / "welcome.png", welcome, w, h, 3)
    if args.preview:
        preview(args.preview)
    if args.check:
        return check()
    if not any((args.write_sources, args.into, args.calamares, args.preview, args.check)):
        parser.error("aucune action")
    return 0


if __name__ == "__main__":
    sys.exit(main())
