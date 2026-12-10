#!/usr/bin/env python3
"""Outils de remasterisation : rejeu El Torito, couche casper, ligne de commande."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# xorriso : s = 2048 octets, d = 512 octets (man xorriso, interval reader).
# Vérifié sur xubuntu-26.04.1-minimal : 0s-15s = 32768 octets,
# 6302740d-6313035d = l'image EFI de 5271552 octets.
UNITS = {
    "k": 1024,
    "m": 1024**2,
    "g": 1024**3,
    "t": 1024**4,
    "s": 2048,
    "d": 512,
}

INTERVAL_RE = re.compile(
    r"^--interval:local_fs:(?P<start>\d+)(?P<su>[a-z])-(?P<end>\d+)(?P<eu>[a-z]):(?P<flags>[^:]*):(?P<path>.*)$"
)

# Options du rapport « features » qui prennent une valeur.
FEATURE_WITH_ARG = {"-iso-level", "-V", "-volid"}

CONSOLE = "console=ttyS0,115200n8"
APPARMOR_TOKENS = ("security=apparmor", "apparmor=1")


def run_xorriso_report(iso: Path, mode: str) -> str:
    cmd = ["xorriso", "-indev", str(iso), mode, "as_mkisofs"]
    proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return proc.stdout


def shlex_report(text: str) -> list[str]:
    import shlex

    tokens = shlex.split(text)
    if not tokens or not tokens[0].startswith("-"):
        raise SystemExit(f"rapport xorriso inattendu : {text[:200]!r}")
    return tokens


def interval_count(start: str, su: str, end: str, eu: str) -> int:
    if su not in UNITS or eu not in UNITS:
        raise SystemExit(f"unité d'intervalle inconnue : {su}/{eu}")
    start_b = int(start) * UNITS[su]
    end_excl = (int(end) + 1) * UNITS[eu]
    count = end_excl - start_b
    if count <= 0:
        raise SystemExit("intervalle El Torito vide ou inversé")
    return count


def rewrite_local_intervals(tokens: list[str], iso: Path, dest_dir: Path) -> list[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    out: list[str] = []
    index = 0
    iso_bytes = iso.stat().st_size
    for token in tokens:
        match = INTERVAL_RE.match(token)
        if not match:
            out.append(token)
            continue
        count = interval_count(match["start"], match["su"], match["end"], match["eu"])
        start_b = int(match["start"]) * UNITS[match["su"]]
        if start_b + count > iso_bytes:
            raise SystemExit(
                f"intervalle hors de l'ISO ({start_b}+{count} > {iso_bytes})"
            )
        blob = dest_dir / f"interval-{index}.img"
        with iso.open("rb") as src, blob.open("wb") as dst:
            src.seek(start_b)
            remaining = count
            while remaining:
                chunk = src.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise SystemExit("lecture d'intervalle tronquée")
                dst.write(chunk)
                remaining -= len(chunk)
        if blob.stat().st_size != count:
            raise SystemExit(f"taille extraite inattendue pour {blob}")
        unit = match["su"]
        if match["su"] == match["eu"] and count % UNITS[unit] == 0:
            blocks = count // UNITS[unit]
            rewritten = (
                f"--interval:local_fs:0{unit}-{blocks - 1}{unit}:"
                f"{match['flags']}:{blob.resolve()}"
            )
        else:
            rewritten = (
                f"--interval:local_fs:0-{count - 1}:{match['flags']}:{blob.resolve()}"
            )
        out.append(rewritten)
        index += 1
    if index == 0:
        raise SystemExit("aucun intervalle local_fs dans le rapport El Torito")
    return out


def merge_features(features: list[str], eltorito: list[str]) -> list[str]:
    present = set(eltorito)
    merged: list[str] = []
    i = 0
    while i < len(features):
        token = features[i]
        takes_arg = token in FEATURE_WITH_ARG
        if token in present:
            i += 2 if takes_arg else 1
            continue
        merged.append(token)
        if takes_arg:
            if i + 1 >= len(features):
                raise SystemExit(f"option sans valeur : {token}")
            merged.append(features[i + 1])
            i += 2
        else:
            i += 1
    merged.extend(eltorito)
    return merged


def cmd_extract_boot(iso: Path, dest_dir: Path, json_path: Path) -> None:
    features = shlex_report(run_xorriso_report(iso, "-assess_indev_features"))
    raw = run_xorriso_report(iso, "-report_el_torito")
    eltorito = shlex_report(raw)
    rewritten = rewrite_local_intervals(eltorito, iso, dest_dir)
    args = merge_features(features, rewritten)
    dest_dir.mkdir(parents=True, exist_ok=True)
    (dest_dir / "report-el-torito.txt").write_text(raw, encoding="utf-8")
    (dest_dir / "report-features.txt").write_text(
        "\n".join(features) + "\n", encoding="utf-8"
    )
    json_path.write_text(json.dumps(args), encoding="utf-8")
    print(f"intervalles extraits dans {dest_dir}")
    print(f"arguments mkisofs : {len(args)}")


def ensure_iso_level_3(args: list[str]) -> list[str]:
    """Les squashfs de plus de 4 Gio exigent l'ISO 9660 niveau 3."""
    out: list[str] = []
    i = 0
    seen = False
    while i < len(args):
        token = args[i]
        if token == "-iso-level" and i + 1 < len(args):
            out.extend(["-iso-level", "3"])
            seen = True
            i += 2
            continue
        out.append(token)
        i += 1
    if not seen:
        out = ["-iso-level", "3", *out]
    return out


def iso_level_from_args(args: list[str]) -> str:
    for index, token in enumerate(args):
        if token == "-iso-level" and index + 1 < len(args):
            return args[index + 1]
    return "absent"


def iso_level_from_assess(text: str) -> str:
    """Niveau lu dans « xorriso -assess_indev_features plain ».

    « -pvd_info » ne contient pas le niveau. assess_indev_features est
    l'équivalent qui l'écrit : « Indev feature: iso_level=N ».
    """
    matches = re.findall(r"(?m)^Indev feature: iso_level=([0-9]+)\s*$", text)
    if len(matches) != 1:
        raise SystemExit(f"niveau ISO illisible ({len(matches)} lignes iso_level)")
    return matches[0]


def read_iso_level(iso: Path) -> str:
    proc = subprocess.run(
        ["xorriso", "-indev", str(iso), "-assess_indev_features", "plain"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(proc.stderr or "xorriso -assess_indev_features a échoué")
    return iso_level_from_assess(proc.stdout)


def cmd_pack(json_path: Path, output: Path, tree: Path) -> None:
    args = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(args, list) or not args:
        raise SystemExit("fichier d'arguments mkisofs vide")
    args = ensure_iso_level_3([str(item) for item in args])
    level = iso_level_from_args(args)
    if level != "3":
        raise SystemExit(f"niveau ISO 9660 effectif refusé : {level}")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["xorriso", "-as", "mkisofs", *args, "-o", str(output), str(tree)]
    print(f"iso9660_level={level}", flush=True)
    print("xorriso -as mkisofs rejoue le rapport El Torito de l'ISO source", flush=True)
    subprocess.run(cmd, check=True)
    # Le niveau annoncé ici est celui des arguments. La preuve est relue
    # sur l'ISO produite par la commande iso-level.


def layerfs_from_initrd(initrd: Path) -> str:
    data = initrd.read_bytes()
    magic = b"\x28\xb5\x2f\xfd"
    candidates: list[int] = []
    if data.startswith(magic):
        candidates.append(0)
    trailer = b"TRAILER!!!"
    idx = 0
    while True:
        found = data.find(trailer, idx)
        if found < 0:
            break
        j = found + len(trailer)
        while j < len(data) and data[j] == 0:
            j += 1
        if data.startswith(magic, j):
            candidates.append(j)
        idx = found + 1
    seen: set[int] = set()
    for off in candidates:
        if off in seen:
            continue
        seen.add(off)
        proc = subprocess.run(
            ["zstd", "-dc"], input=data[off:], capture_output=True, check=False
        )
        if proc.returncode != 0:
            continue
        text = proc.stdout.decode("latin1", "ignore")
        values = re.findall(r"LAYERFS_PATH=([A-Za-z0-9_./-]+\.squashfs)", text)
        if values:
            return os.path.basename(values[0])
    raise SystemExit(f"LAYERFS_PATH introuvable dans {initrd}")


def layer_chain(top_basename: str) -> list[str]:
    if not top_basename.endswith(".squashfs"):
        raise SystemExit(f"couche inattendue : {top_basename}")
    stem = top_basename[: -len(".squashfs")]
    names: list[str] = []
    while True:
        names.append(stem + ".squashfs")
        if "." not in stem:
            break
        stem = stem.rsplit(".", 1)[0]
    return names


def _insert_token(body: str, token: str) -> str:
    if re.search(rf"(^|\s){re.escape(token)}(\s|$)", body):
        return body
    if " ---" in body:
        return body.replace(" ---", f" {token} ---", 1)
    return body + " " + token


def patch_kernel_line(body: str) -> str:
    if re.search(r"console=ttyS0(?:,\d+[nNeEoO]?\d*)?", body):
        body = re.sub(
            r"console=ttyS0(?:,\d+[nNeEoO]?\d*)?", CONSOLE, body, count=1
        )
    elif " ---" in body:
        body = body.replace(" ---", f" {CONSOLE} ---", 1)
    else:
        body = body + " " + CONSOLE
    for token in APPARMOR_TOKENS:
        body = _insert_token(body, token)
    return body


def patch_text(text: str) -> tuple[str, int]:
    changed = 0
    pieces: list[str] = []
    for line in text.splitlines(keepends=True):
        nl = ""
        body = line
        if body.endswith("\n"):
            nl = "\n"
            body = body[:-1]
        stripped = body.lstrip()
        if (
            stripped.startswith("linux ")
            or stripped.startswith("linux\t")
            or stripped.startswith("append ")
            or stripped.startswith("append\t")
        ):
            new = patch_kernel_line(body)
            if new != body:
                changed += 1
            body = new
        pieces.append(body + nl)
    return "".join(pieces), changed


def cmd_patch_tree(root: Path) -> None:
    total = 0
    files: list[Path] = []
    grub = root / "boot" / "grub"
    iso = root / "isolinux"
    if grub.is_dir():
        files.extend(sorted(grub.rglob("*.cfg")))
    if iso.is_dir():
        files.extend(sorted(iso.rglob("*.cfg")))
    for cfg in files:
        text = cfg.read_text(encoding="utf-8", errors="surrogateescape")
        new, count = patch_text(text)
        if count:
            mode = cfg.stat().st_mode
            cfg.chmod(mode | 0o200)
            cfg.write_text(new, encoding="utf-8", errors="surrogateescape")
            cfg.chmod(mode)
        total += count
        print(f"{cfg.relative_to(root)} : {count}")
    print(f"isolinux={'present' if iso.is_dir() else 'absent'}")
    print(f"lignes_kernel_modifiees={total}")
    if total == 0:
        raise SystemExit("aucune ligne linux/append modifiée")


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(
            "usage: iso_tools.py extract-boot|pack|layerfs|chain|patch-tree ..."
        )
    cmd = sys.argv[1]
    if cmd == "extract-boot":
        cmd_extract_boot(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    elif cmd == "pack":
        cmd_pack(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    elif cmd == "iso-level":
        print(read_iso_level(Path(sys.argv[2])))
    elif cmd == "iso-level-self-test":
        sample = "Indev feature: size=1\nIndev feature: iso_level=3\n"
        if iso_level_from_assess(sample) != "3":
            raise SystemExit("parseur de niveau ISO")
        try:
            iso_level_from_assess("Indev feature: iso_level=3\nIndev feature: iso_level=1\n")
        except SystemExit:
            pass
        else:
            raise SystemExit("deux niveaux ont été acceptés")
        print("iso-level autotest ok")
    elif cmd == "layerfs":
        print(layerfs_from_initrd(Path(sys.argv[2])))
    elif cmd == "chain":
        print("\n".join(layer_chain(sys.argv[2])))
    elif cmd == "patch-tree":
        cmd_patch_tree(Path(sys.argv[2]))
    else:
        raise SystemExit(f"commande inconnue : {cmd}")


if __name__ == "__main__":
    main()
