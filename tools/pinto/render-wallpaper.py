#!/usr/bin/env python3
"""Rend les images d'Agentic OS a partir des sources de Pinto (src/common.py) : fonds, logo, avatar."""
import sys, os, asyncio
UI = os.environ.get("PINTO_UI", "/workspace/agentic-os-ui")
sys.path.insert(0, os.path.join(UI, "src"))
import common as C
from playwright.async_api import async_playwright
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
FONTS = "<style>@font-face{font-family:Urbanist;src:local('Urbanist')}body{margin:0}</style>"
WALLS = [
  ("braise-3840x2160.png", 1920, 1080, 2, C.wallpaper("braise")),
  ("braise-1920x1080.png", 1920, 1080, 1, C.wallpaper("braise")),
  ("braise-centre-1920x1080.png", 1920, 1080, 1, C.wallpaper("braise", cx=960, cy=560)),
  ("grub-1920x1080.png", 1920, 1080, 1, C.wallpaper("braise", cx=960, cy=540, intensity=.6)),
]
async def shot(b, html, w, h, path, scale=1, transparent=False):
    pg = await b.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
    await pg.set_content("<html><head>" + FONTS + "</head><body style='width:%dpx;height:%dpx;overflow:hidden;position:relative;background:%s'>%s</body></html>" % (w, h, "transparent" if transparent else "#0B0B0D", html))
    await pg.screenshot(path=os.path.join(OUT, path), omit_background=transparent)
    await pg.close()
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        for name, w, h, s, svg in WALLS:
            await shot(b, svg + "<style>.wall{position:absolute;inset:0;width:100%;height:100%}</style>", w, h, name, s)
        center = "display:flex;align-items:center;justify-content:center;width:100%;height:100%"
        await shot(b, "<div style='%s'>%s</div>" % (center, C.logo_symbol(512)), 640, 340, "symbole-512.png", 1, True)
        # Plymouth (Pinto 13) : logo 300 px, trait 17, ecart 4,5
        await shot(b, "<div style='%s'>%s</div>" % (center, C.logo_symbol(300, stroke=17, grad_id="p13", gap=4.5)), 320, 170, "plymouth-logo.png", 1, True)
        # Greeter (Pinto 12) : en-tete logo + Agentic OS
        head = ("<div style='%s;gap:12px'>%s<span style=\"font-family:Urbanist;font-weight:800;font-size:22px;color:#F5F4F3\">Agentic "
                "<span style='font-weight:500;color:#B0B0B7'>OS</span></span></div>") % (center, C.logo_symbol(54, stroke=20, grad_id="g12", gap=6))
        await shot(b, head, 240, 48, "greeter-entete.png", 1, True)
        # Avatar « A » (Pinto 12)
        av = ("<div style='%s'><div style=\"width:88px;height:88px;border-radius:20px 20px 20px 7px;background:#1C1C21;border:1px solid rgba(255,255,255,.17);"
              "display:grid;place-items:center;font-family:Urbanist;font-weight:800;font-size:40px;color:#F5F4F3\">A</div></div>") % center
        await shot(b, av, 96, 96, "avatar-a.png", 1, True)
        await b.close()
asyncio.run(main())
