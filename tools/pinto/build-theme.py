#!/usr/bin/env python3
"""Construit Agentic-Braise a partir de Greybird-dark (GPL-2+/CC-BY-SA-3.0+)
en remappant la palette vers Braise (Pinto), plus les pixmaps xfwm4."""
import os, re, shutil, subprocess
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(os.environ.get("PINTO_OUT", "/workspace/agentic-os-pinto"))
REPO = Path(os.environ.get("PINTO_REPO", str(ROOT / "repo")))
GREY = Path(os.environ.get("GREYBIRD_DARK", "/workspace/agentic-os-pinto/rootfs/usr/share/themes/Greybird-dark"))
TREE = REPO / "packaging/emperor-themes/tree"
THEME = TREE / "usr/share/themes/Agentic-Braise"
WALL = TREE / "usr/share/agentic-os/fonds"
ASSETS = ROOT / "assets"

# Greybird-dark -> Braise (docs/theme.md, notes de Pinto)
MAP = {
    "#3b3e3f": "#141418", "#1d1f1f": "#0b0b0d", "#2d2e30": "#1c1c21", "#202223": "#0f0f12",
    "#353839": "#1c1c21", "#313434": "#1c1c21", "#2f3133": "#1c1c21", "#2c2e2f": "#1c1c21",
    "#343637": "#1c1c21", "#36393a": "#1c1c21", "#145ba6": "#d8222b", "#061d34": "#3a0a0e",
    "#09294b": "#3a0a0e", "#398ee7": "#ff2a35", "#eeeeec": "#f5f4f3", "#eeeeee": "#f5f4f3",
    "#fcfcfc": "#f5f4f3", "#959696": "#b0b0b7", "#606567": "#8e8e96", "#686868": "#6b6b70",
    "#888888": "#8e8e96", "#d5d6d6": "#b0b0b7", "#cc0000": "#ff5a62", "#4e9a06": "#4fb286",
    "#f57900": "#e8a33d",
    # bleus d'accent de Greybird -> gris neutres (les liens gardent leur bleu)
    "#0f4278": "#3a3a46", "#13569d": "#2c2c36", "#155eaa": "#32323d", "#125194": "#2a2a33",
    "#114c8b": "#27272f", "#0f457d": "#141418", "#114f8f": "#1b1b22", "#14487e": "#2a2a33",
    "#134477": "#25252d", "#185594": "#1b1b22", "#6788ab": "#8a8a94", "#8caaca": "#8a8a94",
    "#a1b6cb": "#a8a8b2", "#6991b9": "#8a8a94", "#125498": "#2a2a33", "#1459a1": "#2a2a33",
    "#8aadd2": "#aaaab6", "#729dca": "#9a9aa6", "#4e80b4": "#80808c", "#b9cee4": "#cdcdd6",
    "#9bb1c8": "#b0b0ba", "#2a6aad": "#3a3a46", "#2281e4": "#f4f4f7", "#4293e8": "#3a3a46",
    "#66a8ec": "#3a3a46", "#78b2ee": "#3a3a46", "#59a0eb": "#3a3a46", "#1c60a8": "#60606e",
    "#1f63aa": "#60606e", "#0c3662": "#2a2a33",
}

def hexrgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def remap_text(text):
    text = re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: MAP.get(m.group(0).lower(), m.group(0)), text)
    def rgb(m):
        k = "#%02x%02x%02x" % tuple(int(x) for x in m.groups()[:3])
        if k in MAP:
            r, g, b = hexrgb(MAP[k]); rest = m.group(4) or ""
            return ("rgba(%d, %d, %d%s)" if rest else "rgb(%d, %d, %d%s)") % (r, g, b, rest)
        return m.group(0)
    return re.sub(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(,\s*[0-9.]+)?\s*\)", rgb, text)

def neutralise_labels(css):
    """Libelles bleu pale des boutons en fenetre inactive -> neutres ; les liens ne changent pas."""
    out = []
    for line in css.split("\n"):
        if re.search(r"(suggested-action|button):backdrop", line):
            line = re.sub(r"\{ color: #(d0deed|cfd9e4); \}$", "{ color: #dcdce4; }", line, flags=re.I)
        elif line.startswith("scrollbar "):
            line = line.replace("#1a74d3", "#6a6a78")
        out.append(line)
    return "\n".join(out)

def remap_png(path):
    """Recolour Greybird's blue assets (checkboxes, radios) to Braise red."""
    im = Image.open(path).convert("RGBA"); px = im.load(); changed = False
    for y in range(im.height):
        for x in range(im.width):
            r, g, b, a = px[x, y]
            if a and b > r + 40 and b > g + 10:      # blue-ish pixel
                k = min(1.0, (b - r) / 160.0)
                px[x, y] = (min(255, int(216 * k + r * (1 - k))), int(34 * k + g * (1 - k) * .4), int(43 * k + b * (1 - k) * .3), a)
                changed = True
    if changed:
        im.save(path)

OVERRIDE = """
/* ---- Agentic-Braise : surcharges Pinto (menus, panneau ; selection neutre sans trait) ---- */
menubar > menuitem { padding: 4px 8px; }
window.background, .background { background-color: #141418; color: #f5f4f3; }
textview text, treeview.view, .view, iconview { background-color: #0f0f12; color: #f5f4f3; }
.view:selected, treeview.view:selected, iconview:selected, row:selected { background-color: #2A2A33; color: #F4F4F7; box-shadow: none; }
.sidebar, placessidebar, placessidebar list, .thunar .sidebar { background-color: #0f0f12; }
headerbar, .titlebar { background-color: #141418; color: #f5f4f3; box-shadow: none; border-bottom: 1px solid #29292d; }
menubar { background-color: #141418; border-bottom: 1px solid #29292d; }
menu, .menu, .context-menu { background-color: #141418; border: 1px solid #29292d; }
menu menuitem:hover, .menu menuitem:hover { background-color: #2A2A33; color: #F4F4F7; box-shadow: none; }
button.suggested-action { background-color: #d8222b; background-image: none; color: #ffffff; border-color: #d8222b; }
button.destructive-action { color: #ff5a62; border-color: #ff5a62; }
entry { background-color: #0f0f12; border: 1px solid #29292d; border-radius: 6px; }
entry:focus { border-color: rgba(255,255,255,0.32); box-shadow: none; }
scrollbar slider { background-color: #3a3a40; border-radius: 3px; min-width: 6px; min-height: 6px; }
tooltip, tooltip.background { background-color: #141418; border: 1px solid #29292d; color: #f5f4f3; }

/* xfce4-panel : barre du haut et barre des lanceurs (dock Boucle) */
.xfce4-panel { background-color: rgba(11,11,13,0.92); background-image: none; color: #f5f4f3; }
.xfce4-panel button { border-radius: 3px; color: #f5f4f3; }
.xfce4-panel button:hover { background-color: rgba(255,255,255,0.09); background-image: none; border-color: transparent; }
.xfce4-panel button:checked, .xfce4-panel .tasklist button:checked { background-color: #2A2A33; background-image: none; box-shadow: none; border-color: transparent; }
.tasklist button { color: #b0b0b7; }
#launcher-dock .xfce4-panel, .xfce4-panel.dock { background-color: #141418; }
#clock-button, #actions-button { font-weight: 600; }
#whiskermenu-button { padding: 0 9px; }
.xfce4-panel .tasklist button { min-width: 210px; padding: 0 10px; }

/* Menu Whisker */
#whiskermenu-window, .whiskermenu, window.whiskermenu { background-color: #141418; border: 1px solid #29292d; }
#whiskermenu-window entry, #whiskermenu-window entry:focus { background-color: #0f0f12; border-color: #3a3a40; }
#whiskermenu-window button.radio:checked, #whiskermenu-window .category-button:checked, #whiskermenu-window radiobutton:checked { background-color: #2A2A33; color: #F4F4F7; box-shadow: none; }
#whiskermenu-window treeview.view, #whiskermenu-window iconview { background-color: #141418; }
#whiskermenu-window treeview.view:selected { background-color: #2A2A33; color: #F4F4F7; box-shadow: none; }
#whiskermenu-window treeview.view:hover { background-color: rgba(255,255,255,0.05); box-shadow: none; }

/* Bureau */
XfdesktopIconView.view, .xfdesktop-icon-view.view { background-color: transparent; color: #f5f4f3; text-shadow: 0 1px 2px rgba(0,0,0,0.9); }
.xfdesktop-icon-view.view:active, XfdesktopIconView.view:active { background-color: rgba(255,255,255,0.09); }

/* xfce4-terminal */
vte-terminal, .xfce4-terminal vte-terminal { padding: 6px 10px; }
"""

NOTIFY = """/* xfce4-notifyd — Agentic-Braise (Pinto, ecran 01) */
#XfceNotifyWindow { background-color: #141418; border: 1px solid #3a3a40; border-radius: 10px 10px 10px 4px; color: #f5f4f3; padding: 4px; }
#XfceNotifyWindow:hover { background-color: #1c1c21; }
#XfceNotifyWindow #summary { font-weight: 700; color: #f5f4f3; }
#XfceNotifyWindow #body { color: #b0b0b7; }
#XfceNotifyWindow button { background-color: #1c1c21; border: 1px solid #29292d; color: #f5f4f3; }
#XfceNotifyWindow progressbar progress { background-color: #ff2a35; }
"""

def build_gtk():
    if THEME.exists():
        shutil.rmtree(THEME)
    THEME.mkdir(parents=True)
    for sub in ["gtk-2.0", "gtk-3.0"]:
        shutil.copytree(GREY / sub, THEME / sub, ignore=shutil.ignore_patterns("gtk.gresource"))
    for f in list(THEME.rglob("*")):
        if f.suffix in (".css", ".svg") or f.name in ("gtkrc", "settings.ini") or f.suffix == ".rc":
            f.write_text(remap_text(f.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
        elif f.suffix == ".png":
            remap_png(f)
    for name in ("gtk.css", "gtk-dark.css"):
        p = THEME / "gtk-3.0" / name
        if p.exists():
            neutral = (Path(__file__).resolve().parent / "neutral-selection.css").read_text(encoding="utf-8")
            p.write_text(neutralise_labels(p.read_text(encoding="utf-8")) + OVERRIDE + neutral, encoding="utf-8")
    (THEME / "gtk-4.0").mkdir()
    (THEME / "gtk-4.0" / "gtk.css").write_text(
        "/* Agentic-Braise GTK 4 : palette Braise (Pinto) */\n"
        "@define-color window_bg_color #141418; @define-color window_fg_color #f5f4f3;\n"
        "@define-color view_bg_color #0f0f12; @define-color view_fg_color #f5f4f3;\n"
        "@define-color headerbar_bg_color #141418; @define-color headerbar_fg_color #f5f4f3;\n"
        "@define-color accent_bg_color #d8222b; @define-color accent_color #ff5a62; @define-color accent_fg_color #ffffff;\n"
        "@define-color popover_bg_color #141418; @define-color card_bg_color #1c1c21;\n"
        "headerbar { border-bottom: 1px solid #2C2C38; box-shadow: none; }\n", encoding="utf-8")
    (THEME / "xfce-notify-4.0").mkdir()
    (THEME / "xfce-notify-4.0" / "gtk.css").write_text(NOTIFY, encoding="utf-8")
    (THEME / "index.theme").write_text(
        "[Desktop Entry]\nType=X-GNOME-Metatheme\nName=Agentic-Braise\n"
        "Comment=Greybird-dark remappe a la palette Braise de Pinto (Agentic OS)\nEncoding=UTF-8\n\n"
        "[X-GNOME-Metatheme]\nGtkTheme=Agentic-Braise\nMetacityTheme=Agentic-Braise\n"
        "IconTheme=Agentic-Braise\nCursorTheme=Adwaita\nButtonLayout=:minimize,maximize,close\n", encoding="utf-8")
    shutil.copy(GREY.parent.parent / "doc/greybird-gtk-theme/copyright" if (GREY.parent.parent / "doc/greybird-gtk-theme/copyright").exists() else Path("/tmp/pinto-pkgs/gb/usr/share/doc/greybird-gtk-theme/copyright"), THEME / "COPYING.Greybird")

# ---------- xfwm4 (dessine d'apres Pinto : titre centre, boutons a droite monochromes, sans filet rouge) ----------
BG, BG_IN, RED, LINE, TX2, TX = (20, 20, 24, 255), (16, 16, 19, 255), (255, 42, 53, 255), (41, 41, 45, 255), (176, 176, 183, 255), (245, 244, 243, 255)
TH = 32  # hauteur de titre (Pinto : 32 px)

def xpm(img, path):
    tmp = path.with_suffix(".png"); img.save(tmp)
    subprocess.check_call(["convert", str(tmp), str(path)]); tmp.unlink()

def top(active, w):
    im = Image.new("RGBA", (w, TH), BG if active else BG_IN); d = ImageDraw.Draw(im)
    d.rectangle([0, TH - 1, w - 1, TH - 1], fill=LINE)
    if active: d.rectangle([0, 0, w - 1, 1], fill=LINE)
    else: d.rectangle([0, 0, w - 1, 0], fill=LINE)
    return im

def corner(active, right):
    im = top(active, 8); d = ImageDraw.Draw(im)
    x = 7 if right else 0
    d.line([(x, 0), (x, TH - 1)], fill=LINE)
    if active: d.rectangle([0, 0, 7, 1], fill=LINE)
    # coin arrondi (rayon 6) : masque transparent sur l'angle exterieur
    mask = Image.new("L", (8, TH), 255); md = ImageDraw.Draw(mask)
    md.rectangle([0, 0, 7, 6], fill=0)
    md.pieslice([0 if not right else -6, 0, 12 if not right else 6, 12], 180 if not right else 270, 270 if not right else 360, fill=255)
    if not right: md.rectangle([6, 0, 7, 6], fill=255)
    else: md.rectangle([0, 0, 1, 6], fill=255)
    im.putalpha(mask)
    return im

def button(kind, active, state):
    S = 4; W, H = 28 * S, TH * S
    im = Image.new("RGBA", (W, H), (BG if active else BG_IN)); d = ImageDraw.Draw(im)
    if state == "prelight": d.rounded_rectangle([1 * S, 5 * S, 27 * S, 27 * S], 4 * S, (34, 34, 40, 255))
    if state == "pressed": d.rounded_rectangle([1 * S, 5 * S, 27 * S, 27 * S], 4 * S, (44, 44, 50, 255))
    c = TX if state in ("prelight", "pressed") else (TX2 if active else (110, 110, 116, 255))
    cx, cy, r, w = 14 * S, 16 * S, int(5.5 * S), int(1.6 * S)
    if kind == "hide": d.line([(cx - r, cy + 3 * S), (cx + r, cy + 3 * S)], fill=c, width=w)
    elif kind == "maximize": d.rectangle([cx - r, cy - r, cx + r, cy + r], outline=c, width=w)
    elif kind == "close":
        d.line([(cx - r, cy - r), (cx + r, cy + r)], fill=c, width=w); d.line([(cx - r, cy + r), (cx + r, cy - r)], fill=c, width=w)
    elif kind == "menu":
        pass  # icone de la fenetre dessinee par xfwm4 lui-meme quand show_app_icon (layout O...)
    im = im.resize((28, TH), Image.LANCZOS)
    d2 = ImageDraw.Draw(im)
    d2.rectangle([0, TH - 1, 27, TH - 1], fill=LINE)
    if active: d2.rectangle([0, 0, 27, 1], fill=LINE)
    else: d2.rectangle([0, 0, 27, 0], fill=LINE)
    return im

def build_xfwm4():
    xf = THEME / "xfwm4"; xf.mkdir(exist_ok=True)
    for a, s in ((True, "active"), (False, "inactive")):
        for i in range(1, 6): xpm(top(a, 16), xf / f"title-{i}-{s}.xpm")
        xpm(corner(a, False), xf / f"top-left-{s}.xpm")
        xpm(corner(a, True), xf / f"top-right-{s}.xpm")
        for side in ("left", "right"):
            xpm(Image.new("RGBA", (1, 16), LINE), xf / f"{side}-{s}.xpm")
        xpm(Image.new("RGBA", (16, 1), LINE), xf / f"bottom-{s}.xpm")
        xpm(Image.new("RGBA", (1, 1), LINE), xf / f"bottom-left-{s}.xpm")
        xpm(Image.new("RGBA", (1, 1), LINE), xf / f"bottom-right-{s}.xpm")
    for kind in ("hide", "maximize", "close", "menu", "shade", "stick"):
        k = kind if kind in ("hide", "maximize", "close", "menu") else "menu"
        for st in ("active", "inactive", "prelight", "pressed"):
            img = button(k, st != "inactive", st if st in ("prelight", "pressed") else "")
            xpm(img, xf / f"{kind}-{st}.xpm")
            if kind in ("maximize", "shade", "stick"):
                xpm(img, xf / f"{kind}-toggled-{st}.xpm")
    (xf / "themerc").write_text(
        "# Agentic-Braise xfwm4 : titre centre, boutons a droite, filet rouge 2 px (Pinto v5)\n"
        "active_text_color=#F5F4F3\ninactive_text_color=#8E8E96\ntitle_alignment=center\n"
        "full_width_title=true\ntitle_shadow_active=false\ntitle_shadow_inactive=false\n"
        "title_vertical_offset_active=1\ntitle_vertical_offset_inactive=1\nbutton_offset=6\n"
        "button_spacing=2\nshadow_delta_height=2\nshadow_delta_width=0\nshadow_delta_x=0\n"
        "shadow_delta_y=-6\nshadow_opacity=45\nframe_border_top=0\nmaximized_offset=0\n", encoding="utf-8")

# ---------- icones : Papirus-Dark d'origine + dossiers rouges Papirus + logo officiel ----------
# Demande d'Emmanuel : plus d'icones redessinees. Agentic-Braise herite de Papirus-Dark et ne
# contient que (1) le logo infini officiel (apps) et (2) des liens symboliques vers les
# dossiers rouges de Papirus-Dark (places). apps, places, devices, mimetypes, actions et status
# viennent de Papirus-Dark. L'avatar utilisateur est la silhouette avatar-default de Papirus.
PAPIRUS = Path(os.environ.get("PAPIRUS_DARK", "/workspace/agentic-os-pinto/rootfs/usr/share/icons/Papirus-Dark"))
LOGO_NAMES = ["emperor-ia", "agentic-os", "start-here", "org.xfce.panel.whiskermenu", "xfce4-whiskermenu"]
FOLDER_COLORS = {"adwaita", "black", "blue", "bluegrey", "breeze", "brown", "carmine", "cyan", "darkcyan",
                 "deeporange", "green", "grey", "indigo", "magenta", "nordic", "orange", "palebrown",
                 "paleorange", "pink", "red", "teal", "violet", "white", "yaru", "yellow"}

def _resolve(p):
    n = 0
    while p.is_symlink() and n < 16:
        t = os.readlink(p)
        p = Path(t) if os.path.isabs(t) else (p.parent / t)
        n += 1
    return p

def red_folder_map(papirus=PAPIRUS):
    """Nom de dossier par defaut -> fichier rouge Papirus correspondant (d'apres les liens de Papirus 48x48)."""
    src = papirus / "48x48" / "places"
    out = {}
    for f in sorted(src.iterdir()):
        n = f.name[:-4] if f.name.endswith(".svg") else None
        if not n:
            continue
        parts = n.split("-")
        if len(parts) >= 2 and parts[0] in ("folder", "user") and parts[1] in FOLDER_COLORS:
            continue  # variantes de couleur explicites : laissees telles quelles
        target = _resolve(f).name
        if "blue" not in target:
            continue
        red = target.replace("-blue-", "-red-").replace("-blue.", "-red.")
        if not (src / red).exists():
            raise SystemExit(f"cible rouge absente dans Papirus : {red} (pour {n})")
        out[n] = red
    return out

def build_icons():
    base = TREE / "usr/share/icons/Agentic-Braise"
    apps = base / "scalable/apps"
    saved = {n: (apps / f"{n}.svg").read_bytes() for n in LOGO_NAMES if (apps / f"{n}.svg").exists()}
    missing = [n for n in LOGO_NAMES if n not in saved]
    if missing:
        raise SystemExit(f"logo officiel introuvable : {missing}")
    if base.exists():
        shutil.rmtree(base)
    apps.mkdir(parents=True)
    for n, data in saved.items():
        (apps / f"{n}.svg").write_bytes(data)
    places = base / "scalable/places"
    places.mkdir(parents=True)
    for n, red in red_folder_map().items():
        os.symlink(f"../../../Papirus-Dark/48x48/places/{red}", places / f"{n}.svg")
    (base / "index.theme").write_text(
        "[Icon Theme]\nName=Agentic-Braise\nComment=Papirus-Dark d'origine, dossiers rouges Papirus, logo officiel Agentic OS\n"
        "Inherits=Papirus-Dark,elementary-xfce-dark,Adwaita,hicolor\n"
        "Directories=scalable/apps,scalable/places\n\n"
        "[scalable/apps]\nSize=48\nMinSize=16\nMaxSize=512\nType=Scalable\nContext=Applications\n\n"
        "[scalable/places]\nSize=48\nMinSize=16\nMaxSize=512\nType=Scalable\nContext=Places\n", encoding="utf-8")

def build_mono():
    """Supprime : la surcouche monochrome dessinee n'existe plus (Papirus-Dark fournit ces icones)."""
    return

def install_art():
    WALL.mkdir(parents=True, exist_ok=True)
    for n in ("braise-1920x1080.png", "braise-centre-1920x1080.png"):
        shutil.copy(ASSETS / n, WALL / n)
    # 3840 : palette 256 couleurs (le grain du fond sert de tramage) pour rester sous la limite d'assets
    Image.open(ASSETS / "braise-3840x2160.png").convert("RGB").quantize(256, dither=Image.FLOYDSTEINBERG).save(WALL / "braise-3840x2160.png", optimize=True)
    logo = TREE / "usr/share/agentic-os"; logo.mkdir(parents=True, exist_ok=True)
    shutil.copy(ASSETS / "symbole-512.png", logo / "logo-symbol.png")
    shutil.copy(ASSETS / "greeter-entete.png", logo / "greeter-entete.png")
    for n in ("agentic-os-symbole.svg", "agentic-os-logo-sombre.svg"):
        shutil.copy(Path("/workspace/agentic-os-ui/logo") / n, logo / n)
    ply = TREE / "usr/share/plymouth/themes/agentic-braise"; ply.mkdir(parents=True, exist_ok=True)
    shutil.copy(ASSETS / "plymouth-logo.png", ply / "logo.png")
    Image.new("RGBA", (220, 3), (32, 32, 38, 255)).save(ply / "track.png")
    Image.new("RGBA", (220, 3), (255, 42, 53, 255)).save(ply / "fill.png")
    e = Image.new("RGBA", (320, 40), (20, 20, 24, 255)); ImageDraw.Draw(e).rectangle([0, 0, 319, 39], outline=(41, 41, 45, 255)); e.save(ply / "entry.png")
    # polices OFL (Pinto : Montserrat interface, Urbanist logo, JetBrains Mono terminal)
    fonts = TREE / "usr/share/fonts/truetype/agentic-os"; fonts.mkdir(parents=True, exist_ok=True)
    g = Path("/usr/share/fonts/truetype/sand-box/google")
    for f in ("Montserrat/Montserrat-VariableFont_wght.ttf", "Urbanist/Urbanist-VariableFont_wght.ttf", "JetBrains Mono/JetBrainsMono-VariableFont_wght.ttf"):
        shutil.copy(g / f, fonts / Path(f).name)
    for lic in Path("/workspace/agentic-os-ui/LICENCES").glob("*"):
        shutil.copy(lic, fonts / lic.name)


# ---------- icones monochromes (places, mimetypes, actions) : tous les noms de Papirus, Dessin de Pinto ----------
def build_mono():
    import common as C
    base = TREE / "usr/share/icons/Agentic-Braise"
    P = Path("/workspace/agentic-os-pinto/rootfs/usr/share/icons/Papirus-Dark")
    def glyph(g, sw="1.8"):
        return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="#B0B0B7" '
                'stroke-width="%s" stroke-linecap="round" stroke-linejoin="round">%s</svg>' % (sw, g))
    folder = C.I["folder"]
    file_ = C.I["file"]
    kinds = {
        "folder": glyph(folder),
        "file": glyph(file_),
        "text": glyph(file_ + '<path d="M8 13h8M8 17h6"/>'),
        "image": glyph(C.I["image"]),
        "music": glyph(C.I["music"]),
        "code": glyph(C.I["code"]),
    }
    def kind_for(name):
        n = name.lower()
        if n.startswith("folder") or n.startswith("user-") or n.startswith("inode-directory"): return "folder"
        if any(k in n for k in ("image", "picture", "photo", "illustrator")): return "image"
        if any(k in n for k in ("audio", "music", "sound", "media-playback")): return "music"
        if any(k in n for k in ("script", "x-python", "text-x-", "html", "css", "json", "shell")): return "code"
        if any(k in n for k in ("text", "document", "pdf", "office", "writer", "markdown", "readme", "x-generic")): return "text"
        return "file"
    written = 0
    first = True
    for cat, extra in (("places", []), ("mimetypes", []), ("actions", ["xfsm-lock", "xfsm-lock-symbolic", "system-lock-screen", "changes-allow", "changes-prevent"]),
                       ("devices", []), ("status", [])):
        names = set(extra)
        for d in P.iterdir():
            sub = d / cat
            if sub.is_dir():
                for f in sub.iterdir():
                    names.add(re.sub(r"\.(svg|png)$", "", f.name))
        out = base / "scalable" / cat
        out.mkdir(parents=True, exist_ok=True)
        for n in names:
            if (out / f"{n}.svg").exists():
                continue
            if cat == "actions":
                if n in ("xfsm-lock", "xfsm-lock-symbolic", "system-lock-screen", "system-lock-screen-symbolic", "lock", "changes-prevent"):
                    (out / f"{n}.svg").write_text(glyph(C.I["lock"]).replace("#B0B0B7", "#F5F4F3"), encoding="utf-8"); written += 1
                continue
            k = kind_for(n)
            (out / f"{n}.svg").write_text(kinds[k], encoding="utf-8"); written += 1
    idx = base / "index.theme"
    t = idx.read_text(encoding="utf-8")
    t = t.replace("Directories=scalable/apps,scalable/places,scalable/devices,scalable/actions",
                  "Directories=scalable/apps,scalable/places,scalable/devices,scalable/actions,scalable/mimetypes,scalable/status")
    t = t.rstrip("\n") + "\n\n[scalable/mimetypes]\nSize=24\nMinSize=8\nMaxSize=512\nType=Scalable\nContext=MimeTypes\n\n[scalable/status]\nSize=24\nMinSize=8\nMaxSize=512\nType=Scalable\nContext=Status\n"
    idx.write_text(t + "\n", encoding="utf-8")
    print("MONO", written)

if __name__ == "__main__":
    build_gtk(); build_xfwm4(); build_icons(); install_art()
    print("THEME_OK", sum(1 for _ in THEME.rglob("*")), "fichiers")
