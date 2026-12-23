#!/usr/bin/env python3
"""Rend les deux fonds crees d'Agentic OS (a plat, uni sombre) en 1920x1080 JPEG.

Le logo est le trace officiel agentic-os-symbole.svg, repris tel quel (memes
chemins, meme masque de croisement, memes couleurs) ; seules sa taille et sa
position changent par une transformation. Les circuits sont des traits droits
horizontaux, verticaux ou a 45 degres, alignes sur une grille de 40 px, mats,
sans halo ni degrade.

Usage : render-fonds-plats.py <logo.svg> <dossier-svg> <dossier-sortie>
"""
import re, sys, io
from pathlib import Path
import cairosvg
from PIL import Image

W, H = 1920, 1080
BG = "#141418"
TRACE = "#3C3C46"      # trait de circuit mat, legerement eclairci
PAD = "#565662"       # pastille de terminaison
ACCENT = "#B8202A"    # rouge mat, une seule pastille


def logo_inner(svg_text):
    m = re.search(r"<svg[^>]*>(.*)</svg>", svg_text, re.S)
    return m.group(1)


def logo(inner, cx, cy, width, uid):
    # Le viewBox officiel est 0 0 240 120.
    s = width / 240.0
    body = inner.replace('id="a"', f'id="a{uid}"').replace('url(#a)', f'url(#a{uid})')
    body = body.replace('id="am"', f'id="am{uid}"').replace('url(#am)', f'url(#am{uid})')
    return (f'<g transform="translate({cx - 120 * s:.3f} {cy - 60 * s:.3f}) scale({s:.5f})">'
            f'{body}</g>')


def trace(points, w=2):
    pts = " ".join(f"{x},{y}" for x, y in points)
    return (f'<polyline points="{pts}" fill="none" stroke="{TRACE}" stroke-width="{w}" '
            f'stroke-linejoin="miter" stroke-linecap="butt"/>')


def pad(x, y, r=5, color=PAD, fill=BG):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{color}" stroke-width="2"/>'


def dot(x, y, r=4, color=PAD):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>'


def svg_doc(body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="{BG}"/>{body}</svg>')


def a_plat(inner):
    # Logo decale a droite (asymetrie), centre optique un peu au-dessus du milieu.
    lx, ly, lw = 1240, 470, 640
    parts = []
    # Axe horizontal a la hauteur du logo, du bord droit du logo jusqu'au bord droit.
    # Rien a gauche du logo : la moitie gauche reste vide pour les icones.
    parts.append(trace([(1600, 470), (1920, 470)]))
    # Point de depart du trait, meme pastille que les autres terminaisons.
    parts.append(pad(1600, 470))
    # Deux traits paralleles au-dessus, venant du bord droit, coudes a 45 degres.
    parts.append(trace([(1920, 190), (1660, 190), (1580, 270), (1400, 270)]))
    parts.append(pad(1400, 270))
    parts.append(trace([(1920, 230), (1680, 230), (1600, 310), (1500, 310)]))
    parts.append(dot(1500, 310, 4))
    # Descente verticale depuis le bord haut.
    parts.append(trace([(1800, 0), (1800, 110)]))
    parts.append(pad(1800, 110))
    # Sous le logo : ligne de base, puis deux descentes qui s'arretent avant le dock.
    parts.append(trace([(1000, 730), (1920, 730)]))
    parts.append(pad(1000, 730))
    parts.append(trace([(1480, 730), (1480, 810), (1400, 890)]))
    parts.append(dot(1400, 890, 4, ACCENT))
    parts.append(trace([(1760, 730), (1760, 870)]))
    parts.append(pad(1760, 870))
    parts.append(logo(inner, lx, ly, lw, "1"))
    return svg_doc("".join(parts))


def uni_sombre(inner):
    return svg_doc(logo(inner, 960, 480, 340, "2"))


def render(svg, out_jpg):
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=W, output_height=H)
    im = Image.open(io.BytesIO(png)).convert("RGB")
    im.save(out_jpg, "JPEG", quality=92, subsampling=0, optimize=True, progressive=True)


def main():
    logo_path, svg_dir, out_dir = map(Path, sys.argv[1:4])
    svg_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    inner = logo_inner(logo_path.read_text())
    for name, fn in (("agentic-os-a-plat", a_plat), ("agentic-os-uni-sombre", uni_sombre)):
        svg = fn(inner)
        (svg_dir / f"{name}.svg").write_text(svg)
        render(svg, out_dir / f"{name}.jpg")
        print(out_dir / f"{name}.jpg")


if __name__ == "__main__":
    main()
