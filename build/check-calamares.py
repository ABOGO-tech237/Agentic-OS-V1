#!/usr/bin/env python3
"""Contrôle de la configuration Calamares d'un rootfs (ou d'une copie).

usage : check-calamares.py ROOT VERSION_ISO [DOSSIER_MODULES_CALAMARES]

Échoue (code 1) si :
- une clé obligatoire du branding manque (slideshow, componentName, strings,
  images) ;
- le diaporama désigne un fichier absent (image ou .qml) ;
- une image du branding est absente ;
- la version affichée (version, shortVersion, versionedName,
  shortVersionedName) ne correspond pas à VERSION_ISO ;
- settings.conf cite un module absent, ou un module de la séquence n'a pas
  le fichier de configuration dont il a besoin ;
- une instance déclare un fichier de configuration absent ;
- bootloader.conf n'a pas les clés nécessaires à GRUB (UEFI et BIOS).
- locale.conf est absent, ou ne fixe pas region "Africa" et zone "Douala",
  ou active un service geoip.
- partition.conf n'a pas de partitionLayout avec une racine / ext4 à 100% ;
- mount.conf n'a pas les montages /proc, /sys, /dev, /run et efivarfs ;
- machineid.conf ne demande pas la création de /etc/machine-id.
- fstab.conf est absent, ou laisse /tmp en tmpfs sur SSD.
- /etc/systemd/system/tmp.mount n'est pas un lien vers /dev/null : systemd
  active tmp.mount par défaut (lien dans local-fs.target.wants), et /tmp
  serait alors en tmpfs malgré fstab.conf.
- le nettoyage du live est absent ou mal placé : instance shellprocess@cleanup
  déclarée, après unpackfs et shellprocess@whiteouts, avant users et
  initramfs, exécutée dans la cible (dontChroot: false), sans « - » devant
  la commande ; script /usr/libexec/agentic-os/cleanup-live-target présent et
  exécutable, dont la liste ALLOWED est exactement casper, calamares,
  calamares-data, libcalamares3.3, libcalamaresui3.3 et xubuntu-live-settings ;
  aucun autoremove ni module packages dans la séquence ou le script ;
  emperor-config ne dépend pas de calamares, et calamares est installé.
Les modules sont cherchés par défaut sous ROOT/usr/lib/*/calamares/modules.
"""
import glob
import re
import os
import sys

# Pas de dépendance à PyYAML : le runner GitHub ne l'installe pas.
# Sous-ensemble YAML suffisant pour settings.conf, branding.desc et les .conf
# des modules : dictionnaires et listes indentés, listes en ligne [a, b],
# scalaires (chaînes entre guillemets, booléens, entiers), commentaires.
class YamlError(Exception):
    pass


def _scalar(tok):
    tok = tok.strip()
    if tok == "":
        return None
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"'):
        return tok[1:-1]
    if tok.startswith("[") and tok.endswith("]"):
        inner = tok[1:-1].strip()
        return [] if not inner else [_scalar(x) for x in _split_flow(inner)]
    low = tok.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~"):
        return None
    try:
        return int(tok)
    except ValueError:
        return tok


def _split_flow(inner):
    out, cur, quote = [], "", None
    for ch in inner:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def _strip_comment(line):
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def _is_item(text):
    return text == "-" or text.startswith("- ")


def load_yaml_text(text):
    lines = []
    for raw in text.splitlines():
        if raw.strip() in ("---", "..."):
            continue
        body = _strip_comment(raw).rstrip()
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip(" "))
        lines.append([indent, body.strip()])
    pos = 0

    def is_mapping_item(item):
        return ":" in item and not item.startswith(("'", '"', "["))

    def parse_block(indent):
        nonlocal pos
        if _is_item(lines[pos][1]):
            result = []
            while pos < len(lines) and lines[pos][0] == indent and _is_item(lines[pos][1]):
                item = lines[pos][1][1:].strip()
                pos += 1
                if item and is_mapping_item(item):
                    sub = [[indent + 2, item]]
                    while pos < len(lines) and lines[pos][0] > indent:
                        sub.append(lines[pos])
                        pos += 1
                    result.append(parse_lines(sub))
                elif item == "" and pos < len(lines) and lines[pos][0] > indent:
                    result.append(parse_block(lines[pos][0]))
                else:
                    result.append(_scalar(item))
            return result
        result = {}
        while pos < len(lines) and lines[pos][0] == indent and not _is_item(lines[pos][1]):
            item = lines[pos][1]
            if ":" not in item:
                raise YamlError("ligne non reconnue : " + item)
            key, _, value = item.partition(":")
            key = _scalar(key)
            pos += 1
            if value.strip() == "":
                if pos < len(lines) and (lines[pos][0] > indent or
                                         (lines[pos][0] == indent and _is_item(lines[pos][1]))):
                    result[key] = parse_block(lines[pos][0])
                else:
                    result[key] = None
            else:
                result[key] = _scalar(value)
        return result

    def parse_lines(sub):
        nonlocal pos
        saved_lines = list(lines)
        saved_pos = pos
        lines[:] = sub
        pos = 0
        try:
            value = parse_block(sub[0][0])
            if pos != len(lines):
                raise YamlError("indentation inattendue : " + lines[pos][1])
            return value
        finally:
            lines[:] = saved_lines
            pos = saved_pos

    if not lines:
        return None
    value = parse_block(lines[0][0])
    if pos != len(lines):
        raise YamlError("indentation inattendue : " + lines[pos][1])
    return value


errors = []


def err(msg):
    errors.append(msg)


def load_yaml(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return load_yaml_text(fh.read())
    except FileNotFoundError:
        err(f"fichier absent : {path}")
    except YamlError as exc:
        err(f"YAML invalide : {path} : {exc}")
    return None


def main():
    if len(sys.argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    root = sys.argv[1].rstrip("/") or "/"
    version = sys.argv[2]

    def p(rel):
        return os.path.join(root, rel.lstrip("/"))

    settings_path = p("etc/calamares/settings.conf")
    settings = load_yaml(settings_path)
    if not isinstance(settings, dict):
        if settings is not None:
            err(f"{settings_path} n'est pas un dictionnaire")
        return report()

    # --- branding -------------------------------------------------------
    branding = settings.get("branding")
    if not branding:
        err("settings.conf : clé branding absente")
        return report()
    bdir = p(f"usr/share/calamares/branding/{branding}")
    bpath = os.path.join(bdir, "branding.desc")
    desc = load_yaml(bpath)
    if not isinstance(desc, dict):
        if desc is not None:
            err(f"{bpath} n'est pas un dictionnaire")
        return report()

    for key in ("componentName", "strings", "images", "slideshow"):
        if key not in desc:
            err(f"branding.desc : clé obligatoire absente : {key}")
    if desc.get("componentName", branding) != os.path.basename(bdir):
        err("branding.desc : componentName différent du nom du dossier")

    slideshow = desc.get("slideshow")
    if "slideshow" in desc:
        if isinstance(slideshow, list):
            if not slideshow:
                err("branding.desc : slideshow est une liste vide")
            for item in slideshow:
                if not isinstance(item, str) or not os.path.isfile(os.path.join(bdir, item)):
                    err(f"branding.desc : image du diaporama absente : {item}")
        elif isinstance(slideshow, str):
            if not slideshow.lower().endswith(".qml"):
                err(f"branding.desc : slideshow {slideshow} n'est pas un fichier .qml")
            elif not os.path.isfile(os.path.join(bdir, slideshow)):
                err(f"branding.desc : diaporama QML absent : {slideshow}")
            api = desc.get("slideshowAPI")
            if api not in (1, 2):
                err(f"branding.desc : slideshowAPI doit valoir 1 ou 2 (lu : {api!r})")
        else:
            err("branding.desc : slideshow doit être une liste d'images ou un fichier .qml")

    images = desc.get("images") or {}
    if not isinstance(images, dict):
        err("branding.desc : images n'est pas un dictionnaire")
        images = {}
    for key in ("productLogo", "productIcon", "productWelcome"):
        if key not in images:
            err(f"branding.desc : images.{key} absent")
    for key, value in images.items():
        if not isinstance(value, str) or not os.path.isfile(os.path.join(bdir, value)):
            err(f"branding.desc : image absente : images.{key} = {value}")

    strings = desc.get("strings") or {}
    if not isinstance(strings, dict):
        err("branding.desc : strings n'est pas un dictionnaire")
        strings = {}
    for key in ("productName", "shortProductName", "version", "shortVersion",
                "versionedName", "shortVersionedName", "bootloaderEntryName"):
        if key not in strings:
            err(f"branding.desc : strings.{key} absent")
    for key in ("version", "shortVersion"):
        if key in strings and str(strings[key]) != version:
            err(f"branding.desc : strings.{key} = {strings[key]!r}, attendu {version!r}")
    for key in ("versionedName", "shortVersionedName"):
        if key in strings and not str(strings[key]).endswith(" " + version):
            err(f"branding.desc : strings.{key} = {strings[key]!r}, doit finir par ' {version}'")

    # --- modules --------------------------------------------------------
    if len(sys.argv) == 4:
        moddirs = [sys.argv[3]]
    else:
        moddirs = sorted(glob.glob(p("usr/lib/*/calamares/modules")))
    search = settings.get("modules-search") or ["local"]
    local_dirs = []
    for entry in search:
        if entry == "local":
            local_dirs.append(p("etc/calamares/modules"))
        elif isinstance(entry, str):
            local_dirs.append(p(entry))
    module_roots = [d for d in local_dirs + moddirs if os.path.isdir(d)]

    def module_dir(name):
        for d in module_roots:
            cand = os.path.join(d, name)
            if os.path.isdir(cand):
                return cand
        return None

    instances = {}
    for inst in settings.get("instances") or []:
        if isinstance(inst, dict) and "id" in inst and "module" in inst:
            instances[(inst["module"], inst["id"])] = inst

    # Modules qui échouent ou ne font rien sans leur fichier de configuration.
    needs_conf = {"unpackfs", "shellprocess", "bootloader", "grubcfg", "partition", "mount", "machineid", "fstab"}
    sequence = settings.get("sequence") or []
    seen = []
    locale_checked = False
    fstab_checked = False
    checked_once = set()
    for step in sequence:
        if not isinstance(step, dict):
            continue
        for phase in ("show", "exec"):
            for item in step.get(phase) or []:
                seen.append((phase, str(item)))
    if not seen:
        err("settings.conf : séquence vide")

    check_tmp_mount(p("etc/systemd/system/tmp.mount"))
    check_cleanup(root, settings, seen)

    for phase, item in seen:
        if "@" in item:
            module, ident = item.split("@", 1)
            inst = instances.get((module, ident))
            if inst is None:
                err(f"settings.conf : instance non déclarée : {item}")
                continue
            conf = inst.get("config") or f"{module}.conf"
        else:
            module, conf = item, f"{item}.conf"
        mdir = module_dir(module)
        if mdir is None:
            err(f"settings.conf : module absent : {module}")
            continue
        conf_path = None
        for d in local_dirs:
            if os.path.isfile(os.path.join(d, conf)):
                conf_path = os.path.join(d, conf)
                break
        if conf_path is None and os.path.isfile(os.path.join(mdir, conf)):
            conf_path = os.path.join(mdir, conf)
        if module in needs_conf and conf_path is None:
            err(f"configuration absente pour le module {item} : {conf}")
            continue
        if "@" in item and conf_path is None:
            declared = instances[(module, ident)].get("config")
            if declared:
                err(f"configuration absente pour l'instance {item} : {declared}")
                continue
        if module == "bootloader" and conf_path is not None:
            check_bootloader(conf_path, root)
        # Le module locale figure dans « show » et dans « exec » : un seul contrôle.
        if module == "locale" and not locale_checked:
            locale_checked = True
            check_locale(conf_path)
        if module == "unpackfs" and conf_path is not None:
            check_unpackfs(conf_path)
        if module == "fstab" and not fstab_checked:
            fstab_checked = True
            check_fstab(conf_path)
        if module == "partition" and conf_path is not None and "partition" not in checked_once:
            checked_once.add("partition")
            check_partition(conf_path)
        if module == "mount" and conf_path is not None and "mount" not in checked_once:
            checked_once.add("mount")
            check_mount(conf_path)
        if module == "machineid" and conf_path is not None and "machineid" not in checked_once:
            checked_once.add("machineid")
            check_machineid(conf_path)
    return report()


def check_bootloader(path, root):
    conf = load_yaml(path)
    if not isinstance(conf, dict):
        err(f"{path} n'est pas un dictionnaire")
        return
    if conf.get("efiBootLoader") != "grub" and "efiBootLoaderVar" not in conf:
        err(f"bootloader.conf : efiBootLoader doit valoir \"grub\" (lu : {conf.get('efiBootLoader')!r})")
    if not conf.get("efiBootloaderId"):
        err("bootloader.conf : efiBootloaderId absent (sinon le dossier EFI prend bootloaderEntryName)")
    if "installEFIFallback" in conf and not isinstance(conf["installEFIFallback"], bool):
        err("bootloader.conf : installEFIFallback doit être un booléen")
    allowed = {"efiBootLoaderVar", "efiBootLoader", "kernelSearchPath", "kernelName",
               "kernelParams", "kernelPattern", "loaderEntries", "refindKernelList",
               "grubInstall", "grubMkconfig", "grubCfg", "grubProbe", "efiBootMgr",
               "efiBootloaderId", "installEFIFallback"}
    for key in conf:
        if key not in allowed:
            err(f"bootloader.conf : clé inconnue du schéma : {key}")
    for key in ("grubInstall", "grubMkconfig", "grubProbe", "efiBootMgr"):
        value = conf.get(key)
        if not isinstance(value, str) or not value:
            err(f"bootloader.conf : {key} absent")
        elif root != "" and not os.path.exists(os.path.join(root, value.lstrip("/"))):
            err(f"bootloader.conf : {key} introuvable dans la cible : {value}")
    if not isinstance(conf.get("grubCfg"), str) or not conf.get("grubCfg"):
        err("bootloader.conf : grubCfg absent")


def check_locale(path):
    # Sans locale.conf, Calamares 3.3.14 propose America/New_York.
    if path is None:
        err("configuration absente pour le module locale : locale.conf")
        return
    conf = load_yaml(path)
    if not isinstance(conf, dict):
        err(f"{path} : locale.conf illisible")
        return
    if conf.get("region") != "Africa":
        err(f"locale.conf : region doit valoir 'Africa' (lu : {conf.get('region')!r})")
    if conf.get("zone") != "Douala":
        err(f"locale.conf : zone doit valoir 'Douala' (lu : {conf.get('zone')!r})")
    geoip = conf.get("geoip")
    if isinstance(geoip, dict) and geoip.get("style") not in (None, "none"):
        err(f"locale.conf : geoip.style doit être absent ou 'none' (lu : {geoip.get('style')!r})")


def check_partition(path):
    # Sans partitionLayout explicite, le Calamares Ubuntu 3.3.14 de l'ISO
    # ne crée pas la racine lors de « Effacer le disque ».
    conf = load_yaml(path)
    if not isinstance(conf, dict):
        err(f"{path} : partition.conf illisible")
        return
    layout = conf.get("partitionLayout")
    if not isinstance(layout, list) or not layout:
        err("partition.conf : partitionLayout absent ou vide, la racine / ne serait pas créée")
        return
    roots = [e for e in layout if isinstance(e, dict) and e.get("mountPoint") == "/"]
    if not roots:
        err("partition.conf : aucune entrée de partitionLayout montée sur /")
        return
    root = roots[0]
    if str(root.get("size", "")).strip() != "100%":
        err(f"partition.conf : la racine / doit prendre 100% de l'espace restant (lu : {root.get('size')!r})")
    if root.get("filesystem") not in (None, "ext4"):
        err(f"partition.conf : la racine / doit être en ext4 (lu : {root.get('filesystem')!r})")
    if root.get("onlyPresentWithEncryption") is True:
        err("partition.conf : la racine / ne doit pas être réservée au chiffrement")
    table = conf.get("defaultPartitionTableType")
    if table not in (None, "", "msdos"):
        err(f"partition.conf : defaultPartitionTableType {table!r} : en BIOS, GPT exige une partition bios_grub")


def check_mount(path):
    conf = load_yaml(path)
    if not isinstance(conf, dict):
        err(f"{path} : mount.conf illisible")
        return
    mounts = conf.get("extraMounts")
    if not isinstance(mounts, list):
        err("mount.conf : extraMounts absent")
        return
    present = {m.get("mountPoint") for m in mounts if isinstance(m, dict)}
    for mp in ("/proc", "/sys", "/dev", "/run", "/sys/firmware/efi/efivars"):
        if mp not in present:
            err(f"mount.conf : montage {mp} absent de extraMounts")
    for m in mounts:
        if isinstance(m, dict) and m.get("mountPoint") == "/sys/firmware/efi/efivars" and m.get("efi") is not True:
            err("mount.conf : efivarfs doit être réservé à l'UEFI (efi: true)")


def check_fstab(path):
    # Sans fstab.conf, fstab/main.py met /tmp en tmpfs quand la racine est sur SSD.
    if path is None:
        err("configuration absente pour le module fstab : fstab.conf")
        return
    conf = load_yaml(path)
    if not isinstance(conf, dict):
        err(f"{path} : fstab.conf illisible")
        return
    tmp = conf.get("tmpOptions")
    if not isinstance(tmp, dict):
        err("fstab.conf : tmpOptions absent")
        return
    ssd = tmp.get("ssd")
    default = tmp.get("default")
    if not isinstance(ssd, dict) or ssd.get("tmpfs") is not False:
        err("fstab.conf : tmpOptions.ssd.tmpfs doit valoir false pour garder /tmp sur le disque")
    if not isinstance(default, dict) or default.get("tmpfs") is not False:
        err("fstab.conf : tmpOptions.default.tmpfs doit valoir false")


CLEANUP_ALLOWED = {"casper", "calamares", "calamares-data", "libcalamares3.3",
                   "libcalamaresui3.3", "xubuntu-live-settings"}


def check_cleanup(root, settings, seen):
    def p(rel):
        return os.path.join(root, rel.lstrip("/"))

    execs = [item for phase, item in seen if phase == "exec"]
    name = "shellprocess@cleanup"
    if name not in execs:
        err("settings.conf : shellprocess@cleanup absent de la séquence exec")
        return
    pos = execs.index(name)
    for before in ("unpackfs", "shellprocess@whiteouts"):
        if before not in execs or execs.index(before) > pos:
            err(f"settings.conf : {name} doit venir après {before}")
    for after in ("users", "initramfs"):
        idx = [i for i, item in enumerate(execs) if item == after or item.startswith(after + "@")]
        if idx and min(idx) < pos:
            err(f"settings.conf : {name} doit venir avant {after}")
    if any(item == "packages" or item.startswith("packages@") for _, item in seen):
        err("settings.conf : le module packages est présent (il lance autoremove)")

    inst = None
    for i in settings.get("instances") or []:
        if isinstance(i, dict) and i.get("module") == "shellprocess" and str(i.get("id")) == "cleanup":
            inst = i
    conf_name = (inst or {}).get("config") or "shellprocess.conf"
    conf_path = p(f"etc/calamares/modules/{conf_name}")
    conf = load_yaml(conf_path) if os.path.isfile(conf_path) else None
    if not isinstance(conf, dict):
        err(f"configuration absente ou illisible pour {name} : {conf_name}")
    else:
        if conf.get("dontChroot", False) is not False:
            err(f"{conf_name} : dontChroot doit être false (exécution dans la cible)")
        script = conf.get("script")
        cmds = script if isinstance(script, list) else [script]
        cmds = [str(c) for c in cmds if c is not None]
        if not any("cleanup-live-target" in c for c in cmds):
            err(f"{conf_name} : le script cleanup-live-target n'est pas appelé")
        for c in cmds:
            if c.lstrip().startswith("-"):
                err(f"{conf_name} : commande précédée de « - », un échec serait ignoré : {c}")
            if "autoremove" in c:
                err(f"{conf_name} : autoremove interdit")

    sp = p("usr/libexec/agentic-os/cleanup-live-target")
    if not os.path.isfile(sp):
        err("script de nettoyage absent : /usr/libexec/agentic-os/cleanup-live-target")
    else:
        if not os.access(sp, os.X_OK):
            err("script de nettoyage non exécutable : /usr/libexec/agentic-os/cleanup-live-target")
        text = open(sp, encoding="utf-8").read()
        m = re.search(r'^ALLOWED=\(([^)]*)\)', text, re.M)
        allowed = set(m.group(1).split()) if m else set()
        if allowed != CLEANUP_ALLOWED:
            err("cleanup-live-target : la liste ALLOWED doit être exactement "
                + ", ".join(sorted(CLEANUP_ALLOWED)) + f" (lue : {', '.join(sorted(allowed)) or 'aucune'})")
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("#"):
                continue
            if re.search(r"""(^|[\s"'])(--auto-remove|autoremove)([\s"']|$)""", s) and "--no-auto-remove" not in s:
                err(f"cleanup-live-target : autoremove interdit : {s}")
            if (re.search(r'(^|[\s;(])apt-get\s', s) or "APT[@]" in s) \
                    and re.search(r'\sremove(\s|$)', s) and "--no-auto-remove" not in s:
                err(f"cleanup-live-target : retrait sans --no-auto-remove : {s}")

    status = p("var/lib/dpkg/status")
    if os.path.isfile(status):
        pkgs = {}
        for para in open(status, encoding="utf-8", errors="replace").read().split("\n\n"):
            d = {}
            for line in para.splitlines():
                if ":" in line and not line.startswith(" "):
                    k, v = line.split(":", 1)
                    d[k] = v.strip()
            if "Package" in d:
                pkgs[d["Package"]] = d
        ec = pkgs.get("emperor-config")
        if ec is not None:
            deps = " ".join(ec.get(k, "") for k in ("Depends", "Pre-Depends", "Recommends"))
            if re.search(r'(^|[\s,|])calamares([\s,|(]|$)', deps):
                err("emperor-config dépend encore de calamares : son retrait emporterait emperor-config")
        cal = pkgs.get("calamares")
        if cal is None or "installed" not in cal.get("Status", "") or "not-installed" in cal.get("Status", ""):
            err("calamares n'est pas installé dans le système live")


def check_tmp_mount(path):
    if not os.path.islink(path) or os.readlink(path) != "/dev/null":
        err("/etc/systemd/system/tmp.mount doit être un lien vers /dev/null (tmp.mount masqué), sinon /tmp est en tmpfs")


def check_machineid(path):
    conf = load_yaml(path)
    if not isinstance(conf, dict):
        err(f"{path} : machineid.conf illisible")
        return
    if conf.get("systemd") is not True:
        err("machineid.conf : systemd doit valoir true, sinon aucun /etc/machine-id n'est créé")


def check_unpackfs(path):
    conf = load_yaml(path)
    if not isinstance(conf, dict) or not conf.get("unpack"):
        err(f"{path} : clé unpack absente")


def report():
    if errors:
        for e in errors:
            print(f"check-calamares : {e}", file=sys.stderr)
        print(f"check-calamares : {len(errors)} erreur(s)", file=sys.stderr)
        return 1
    print("check-calamares : configuration Calamares conforme")
    return 0


if __name__ == "__main__":
    sys.exit(main())
