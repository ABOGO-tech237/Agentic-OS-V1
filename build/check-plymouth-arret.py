#!/usr/bin/env python3
"""Contrôle du thème Plymouth agentic-braise : sprites des callbacks et consigne de retrait.

Dans le langage script de Plymouth, une variable absente des globales est créée
dans les locales de la fonction ; un sprite rangé dans une telle variable est
détruit au retour du callback (sprite_free pose remove_me). Tout objet qui porte
un sprite et qui est utilisé dans une fonction doit donc être créé au niveau global.

Contrôles :
  - chaque « nom.sprite » utilisé dans une fonction a « nom.sprite = ... » au niveau global ;
  - logo-nu.png présent à côté du script, même taille que logo.png ;
  - la consigne de retrait n'est affichee que si stopping ;
  - le statut et la consigne sont rendus (Image.Text) au chargement, quand stopping,
    et consigne_draw()/status_show() ne rendent plus de texte (police absente apres
    le passage de plymouthd dans /run/initramfs a l'arret) ;
  - les points du mot de passe sont limites par MAX_DOTS (1 a 32) ;
  - la constante CASPER du script est exactement le MSG de casper-stop, si casper-stop est fourni.

Usage : check-plymouth-arret.py SCRIPT [CASPER_STOP]
        check-plymouth-arret.py --self-test
Code de sortie : 0 conforme, 1 défaut.
"""
import re
import struct
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
THEME = REPO / "packaging/emperor-themes/tree/usr/share/plymouth/themes/agentic-braise"


def strip_comments(src):
    out = []
    for line in src.splitlines():
        res, q, i = [], None, 0
        while i < len(line):
            c = line[i]
            if q:
                res.append(c)
                if c == q:
                    q = None
            elif c in "\"'":
                q = c
                res.append(c)
            elif c == "#":
                break
            else:
                res.append(c)
            i += 1
        out.append("".join(res))
    return "\n".join(out)


def split_scopes(src):
    """Renvoie (texte global, [(nom de fonction, corps)])."""
    src = strip_comments(src)
    glob, funcs = [], []
    i, n = 0, len(src)
    fun_re = re.compile(r"\bfun\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
    while i < n:
        m = fun_re.search(src, i)
        if not m:
            glob.append(src[i:])
            break
        glob.append(src[i:m.start()])
        j = src.find("{", m.end())
        if j < 0:
            break
        depth, k, q = 0, j, None
        while k < n:
            c = src[k]
            if q:
                if c == q:
                    q = None
            elif c in "\"'":
                q = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        funcs.append((m.group(1), src[j + 1:k]))
        i = k + 1
    return "".join(glob), funcs


def called_functions(body, bodies):
    """Fonctions appelees depuis body, directement ou indirectement."""
    seen, todo = set(), [body]
    while todo:
        b = todo.pop()
        for name in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", b):
            if name in bodies and name not in seen:
                seen.add(name)
                todo.append(bodies[name])
    return seen


def check_prerendered(glob, funcs, errors):
    bodies = {}
    for name, body in funcs:
        bodies[name] = bodies.get(name, "") + body
    for target in ("consigne_draw", "status_show"):
        if target not in bodies:
            errors.append(f"{target}() introuvable")
            continue
        if re.search(r"\bImage\s*\.\s*Text\s*\(", bodies[target]):
            errors.append(f"{target}() appelle Image.Text : texte illisible apres le changement de racine")
        for callee in sorted(called_functions(bodies[target], bodies)):
            if callee != target and re.search(r"\bImage\s*\.\s*Text\s*\(", bodies[callee]):
                errors.append(f"{target}() appelle {callee}() qui appelle Image.Text")
    # Images rendues au chargement, sous « if (stopping) ».
    blocks = []
    for m in re.finditer(r"if\s*\(\s*stopping\s*\)\s*\{", glob):
        depth, k = 0, m.end() - 1
        while k < len(glob):
            if glob[k] == "{":
                depth += 1
            elif glob[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        blocks.append(glob[m.end():k])
    loaded = "\n".join(blocks)
    wanted = {
        "statut": r"\bstatus\.image\s*=\s*Image\.Text\s*\(",
        "consigne (ligne entiere)": r"\bconsigne\.image\s*=\s*Image\.Text\s*\(",
        "consigne (premiere moitie)": r"\bconsigne\.a\s*=\s*Image\.Text\s*\(",
        "consigne (seconde moitie)": r"\bconsigne\.b\s*=\s*Image\.Text\s*\(",
    }
    for label, pat in wanted.items():
        if not re.search(pat, loaded):
            errors.append(f"image du {label} non creee au chargement sous « if (stopping) »")


def png_size(path):
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", data[16:24])


def check(script, casper_stop=None):
    errors = []
    script = Path(script)
    if not script.is_file():
        return [f"script absent : {script}"]
    glob, funcs = split_scopes(script.read_text(encoding="utf-8"))
    global_sprites = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\.sprite\s*=(?!=)", glob))
    for name, body in funcs:
        used = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\.sprite\b", body))
        for obj in sorted(used):
            if obj not in global_sprites:
                errors.append(f"{name} : « {obj}.sprite » n'est pas créé au niveau global")
    theme = script.parent
    nu = theme / "logo-nu.png"
    if not nu.is_file():
        errors.append(f"logo-nu.png absent : {nu}")
    elif (theme / "logo.png").is_file() and png_size(nu) != png_size(theme / "logo.png"):
        errors.append("logo-nu.png n'a pas la taille de logo.png")
    # Consigne de retrait reservee a l'arret et au redemarrage.
    calls = [body for name, body in funcs if re.search(r"\bconsigne_(show|draw)\s*\(", body)
             and name not in ("consigne_show",)]
    cond = re.search(r"if\s*\(([^)]*CASPER[^)]*)\)\s*\{\s*consigne_show\s*\(", glob + "\n".join(b for _, b in funcs))
    if not cond:
        errors.append("appel de consigne_show sous condition introuvable")
    elif not re.search(r"\bstopping\b", cond.group(1)):
        errors.append(f"la consigne n'est pas reservee a l'arret : condition « {cond.group(1).strip()} »")
    # Points du mot de passe limites.
    m = re.search(r"^\s*MAX_DOTS\s*=\s*(\d+)\s*;", glob, re.M)
    if not m:
        errors.append("MAX_DOTS introuvable au niveau global")
    elif not 1 <= int(m.group(1)) <= 32:
        errors.append(f"MAX_DOTS = {m.group(1)} hors de 1..32")
    pwd = [body for name, body in funcs if name == "display_password_cb"]
    if not pwd or not re.search(r"if\s*\(\s*n\s*>\s*MAX_DOTS\s*\)\s*n\s*=\s*MAX_DOTS", pwd[0]) \
            or not re.search(r"for\s*\([^)]*i\s*<\s*n\s*;", pwd[0]):
        errors.append("display_password_cb ne limite pas les points a MAX_DOTS")
    check_prerendered(glob, funcs, errors)
    if casper_stop is not None:
        cs = Path(casper_stop)
        if not cs.is_file():
            errors.append(f"casper-stop absent : {cs}")
        else:
            m = re.search(r'^\s*MSG="(.*)"\s*$', cs.read_text(encoding="utf-8", errors="replace"), re.M)
            c = re.search(r'^\s*CASPER\s*=\s*"(.*)";', glob, re.M)
            if not m:
                errors.append("casper-stop : ligne MSG=\"...\" introuvable")
            elif not c:
                errors.append("script : constante CASPER introuvable")
            elif m.group(1) != c.group(1):
                errors.append(f"CASPER « {c.group(1)} » diffère du MSG de casper-stop « {m.group(1)} »")
    return errors


def self_test():
    failures = []
    base = (THEME / "agentic-braise.script").read_text(encoding="utf-8")
    logo = (THEME / "logo.png").read_bytes()
    nu = (THEME / "logo-nu.png").read_bytes()
    casper = 'MSG="Please remove the installation medium, then press ENTER: "\n'

    def case(name, script_text, with_nu=True, casper_text=casper, expect_fail=True):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "t.script").write_text(script_text, encoding="utf-8")
            (d / "logo.png").write_bytes(logo)
            if with_nu:
                (d / "logo-nu.png").write_bytes(nu)
            cs = None
            if casper_text is not None:
                cs = d / "casper-stop"
                cs.write_text(casper_text, encoding="utf-8")
            errs = check(d / "t.script", cs)
            if expect_fail and not errs:
                failures.append(f"le cas négatif « {name} » aurait dû échouer")
            if not expect_fail and errs:
                failures.append(f"le cas « {name} » aurait dû passer : {errs}")

    case("reference", base, expect_fail=False)
    # Défaut d'origine : msg.sprite créé dans message_cb seulement.
    old = re.sub(r"^msg\.sprite = Sprite\(\);.*$", "", base, flags=re.M)
    old = old.replace("msg.sprite.SetImage(msg.image);", "msg.sprite = Sprite(msg.image);")
    case("sprite-local-message", old)
    old2 = re.sub(r"^box\.sprite = Sprite\(\);.*$", "", base, flags=re.M)
    old2 = old2.replace("box.sprite.SetImage(box.image);", "box.sprite = Sprite(box.image);")
    case("sprite-local-mot-de-passe", old2)
    # Le script d'origine (9967773) doit être refusé.
    import subprocess
    orig = subprocess.run(["git", "-C", str(REPO), "show",
                           "9967773:packaging/emperor-themes/tree/usr/share/plymouth/themes/agentic-braise/agentic-braise.script"],
                          capture_output=True, text=True)
    if orig.returncode == 0:
        case("script-d-origine", orig.stdout)
    case("sprite-local-dans-commentaire", base + "\n# rien.sprite = ici\n", expect_fail=False)
    case("sans-logo-nu", base, with_nu=False)
    case("casper-modifie", base, casper_text='MSG="Please remove the medium, then press ENTER: "\n')
    case("casper-sans-msg", base, casper_text="# rien\n")
    case("constante-modifiee", base.replace('CASPER = "Please', 'CASPER = "Please '))
    case("consigne-hors-arret", base.replace("text == CASPER && stopping", "text == CASPER"))
    case("sans-limite-points", base.replace("  if (n > MAX_DOTS) n = MAX_DOTS;\n", ""))
    case("limite-points-trop-haute", base.replace("MAX_DOTS = 32;", "MAX_DOTS = 40;"))
    case("boucle-points-non-limitee", base.replace("for (i = 0; i < n; i++)", "for (i = 0; i < bullets; i++)"))
    # Statut et consigne rendus au chargement (police absente apres update-root-fs).
    case("consigne-draw-image-text", base.replace("  img1 = consigne.image;",
         '  img1 = Image.Text("Retirez la clé USB ou le DVD, puis appuyez sur Entrée.", 0.961, 0.957, 0.953, 1, "Montserrat SemiBold 16");'))
    case("status-show-image-text", base.replace("  status.sprite.SetImage(status.image);",
         '  status.image = Image.Text(status.text, 0.722, 0.722, 0.784, 1, "Montserrat 10");\n  status.sprite.SetImage(status.image);'))
    indirect = base.replace("fun consigne_draw() {\n", "fun consigne_draw() {\n  consigne_rendu();\n")
    indirect = indirect.replace("fun consigne_draw() {", 'fun consigne_rendu() {\n  x = Image.Text("a", 1, 1, 1, 1, "Montserrat 10");\n}\n\nfun consigne_draw() {', 1)
    case("consigne-draw-image-text-indirect", indirect)
    case("statut-non-rendu-au-chargement", base.replace("  status.image = Image.Text(status.text,", "  status.late = Image.Text(status.text,", 1))
    case("consigne-non-rendue-au-chargement", base.replace("  consigne.image = Image.Text(consigne.l1,", "  consigne.late = Image.Text(consigne.l1,", 1))
    case("moitie-non-rendue-au-chargement", base.replace("  consigne.b = Image.Text(", "  consigne.lateb = Image.Text(", 1))
    v8 = subprocess.run(["git", "-C", str(REPO), "show",
                         "21ee6d2:packaging/emperor-themes/tree/usr/share/plymouth/themes/agentic-braise/agentic-braise.script"],
                        capture_output=True, text=True)
    if v8.returncode == 0:
        case("script-21ee6d2", v8.stdout)
    else:
        # Clone superficiel (GitHub Actions) : les cas ci-dessus couvrent ce defaut.
        print("autotest : commit 21ee6d2 absent de ce clone, cas « script-21ee6d2 » non joue", file=sys.stderr)
    if failures:
        for f in failures:
            print(f"autotest : {f}", file=sys.stderr)
        return 1
    print("check-plymouth-arret autotest ok")
    return 0


def main(argv):
    if argv[1:] == ["--self-test"]:
        return self_test()
    if len(argv) < 2 or len(argv) > 3:
        print(__doc__, file=sys.stderr)
        return 2
    errs = check(argv[1], argv[2] if len(argv) == 3 else None)
    for e in errs:
        print(f"check-plymouth-arret : {e}", file=sys.stderr)
    if errs:
        return 1
    print("check-plymouth-arret : conforme")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
