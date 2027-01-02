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
        await b.close()
if not (len(sys.argv) > 1 and sys.argv[1] == "--grub"):
    asyncio.run(main())

# Fond GRUB : meme motif et meme cadrage que le fond du greeter, sans les deux cartes.
# Le fond du greeter sera peut-etre deplace vers usr/share/agentic-os/fonds/ : un seul chemin ici.
TREE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "packaging", "emperor-themes", "tree")
GREETER_BG = os.path.join(TREE, "usr", "share", "agentic-os", "fonds", "braise-greeter-1920x1080.jpg")
GRUB_BG = os.path.join(TREE, "boot", "grub", "themes", "agentic-braise", "background.jpg")


def grub_background_sans_cartes(greeter_path=GREETER_BG, reference_path=GRUB_BG):
    """Rend le fond GRUB sans cartes a partir du fond du greeter.

    Le greeter est recale en teinte sur le fond GRUB de reference (ajustement polynomial
    hors cartes), puis seules les zones des deux cartes sont remplacees ; le reste garde
    les pixels de la reference. Si la reference n'a plus de cartes, elle est rendue telle quelle.
    Retourne une image PIL.
    """
    import numpy as np
    from PIL import Image
    from scipy.ndimage import gaussian_filter
    ref_img = Image.open(reference_path)
    c = np.asarray(ref_img.convert("RGB")).astype(float)
    lum = c.mean(2)
    bords = [np.median(lum[386, 500:1400]), np.median(lum[704, 500:1400]), np.median(lum[420:680, 460]),
             np.median(lum[868, 500:1400]), np.median(lum[990, 500:1400]),
             np.median(lum[890:970, 460]), np.median(lum[890:970, 1460])]
    if max(bords) < 30:  # lisere clair des cartes (~41 a 55) absent : rien a retirer
        return None
    g = np.asarray(Image.open(greeter_path).convert("RGB")).astype(float)
    H, W, _ = c.shape
    Y, X = np.mgrid[0:H, 0:W]
    xn = (X - 960) / 960.0
    yn = (Y - 540) / 540.0
    hors = np.ones((H, W), bool)
    hors[335:725, 445:1485] = False
    hors[850:1000, 445:1485] = False
    pred = np.zeros_like(c)
    for k in range(3):
        gb = gaussian_filter(g[..., k], 5)
        cb = gaussian_filter(c[..., k], 5)

        def feats(v):
            return ([np.ones_like(xn), v] + [np.abs(xn) ** i for i in range(1, 5)]
                    + [np.abs(yn) ** j for j in range(1, 5)] + [v * xn ** 2, v * yn ** 2])
        fb = feats(gb)
        A = np.stack([f[hors][::3] for f in fb], 1)
        co = np.linalg.lstsq(A, cb[hors][::3], rcond=None)[0]
        pred[..., k] = sum(a * f for a, f in zip(co, feats(g[..., k])))
    cartes = np.zeros((H, W), np.uint8)
    cartes[384:707, 458:1463] = 255
    cartes[866:992, 458:1463] = 255
    dedans = gaussian_filter(cartes.astype(float), 1.0) > 0
    connu = ~dedans
    res = c - pred
    poids = gaussian_filter(connu.astype(float), 12)
    out = c.copy()
    for k in range(3):
        corr = gaussian_filter(np.where(connu, res[..., k], 0), 12) / np.maximum(poids, 1e-6)
        out[..., k][dedans] = (pred[..., k] + corr)[dedans]
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype("uint8"))


def fondu_bas_noir(img, hauteur=200):
    """Fond les dernieres lignes vers le noir pur : hors 16:9, GRUB (fitwidth, cale en haut)
    complete avec du noir (0,0,0), sans couture visible. None si le bas est deja noir."""
    import numpy as np
    from PIL import Image
    a = np.asarray(img.convert("RGB")).astype(float)
    if a[-1].max() <= 1:
        return None
    t = np.linspace(1, 0, hauteur)
    a[-hauteur:] *= (t * t * (3 - 2 * t))[:, None, None]
    bruit = np.random.default_rng(4).random(a.shape[:2])[:, :, None]  # tramage contre les bandes
    a[-hauteur:-4] = np.floor(a[-hauteur:-4] + bruit[-hauteur:-4])
    return Image.fromarray(a.clip(0, 255).astype("uint8"))


def ecrire_fond_grub(dest):
    from PIL import Image
    img = grub_background_sans_cartes()
    img = fondu_bas_noir(img if img is not None else Image.open(GRUB_BG)) or img
    if img is None:  # fond deja sans cartes : on garde le fichier tel quel, sans recompression
        if os.path.abspath(dest) != os.path.abspath(GRUB_BG):
            import shutil
            shutil.copyfile(GRUB_BG, dest)
        return
    img.save(dest, "JPEG", quality=93, subsampling=0)


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--grub":
    # render-wallpaper.py --grub [sortie.jpg] : regenere seulement le fond GRUB
    ecrire_fond_grub(sys.argv[2] if len(sys.argv) > 2 else GRUB_BG)
    sys.exit(0)
