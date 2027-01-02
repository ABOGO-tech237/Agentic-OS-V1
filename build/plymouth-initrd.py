#!/usr/bin/env python3
"""Met le theme Plymouth agentic-braise dans l'initrd live (casper/initrd).

L'initrd live d'Ubuntu est une suite d'archives cpio : microcodes non compresses,
puis un segment zstd (le systeme de demarrage, avec Plymouth). On ne reecrit que
ce dernier segment ; les segments precedents sont recopies tels quels, donc les
microcodes restent lisibles par le noyau.

Le theme est lu dans la couche haute $UPPER (l'overlay est deja demonte a ce
stade du build), pas dans la vue fusionnee.

Usage : plymouth-initrd.py INITRD DOSSIER_DU_THEME
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

THEME = "agentic-braise"


def cpio_end(data, p):
    while True:
        hdr = data[p:p + 110]
        if hdr[:6] != b"070701":
            raise ValueError("en-tete cpio attendu")
        ns = int(hdr[94:102], 16)
        fs = int(hdr[54:62], 16)
        name = data[p + 110:p + 110 + ns - 1]
        p = (p + 110 + ns + 3) & ~3
        p = (p + fs + 3) & ~3
        if name == b"TRAILER!!!":
            return p


def main():
    initrd, theme_dir = Path(sys.argv[1]), Path(sys.argv[2])
    data = initrd.read_bytes()
    p = 0
    while p < len(data) and data[p:p + 6] == b"070701":
        p = cpio_end(data, p)
        while p < len(data) and data[p] == 0:
            p += 1
    if data[p:p + 4] != b"\x28\xb5\x2f\xfd":
        raise SystemExit("segment zstd introuvable dans l'initrd")
    head, zseg = data[:p], data[p:]
    work = Path(tempfile.mkdtemp(prefix="agentic-initrd-"))
    root = work / "root"
    root.mkdir()
    cpio = subprocess.run(["zstd", "-dc"], input=zseg, capture_output=True, check=True).stdout
    subprocess.run(["cpio", "-idm", "--quiet"], input=cpio, cwd=root, check=True)
    dst = root / "usr/share/plymouth/themes" / THEME
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(theme_dir, dst, symlinks=True)
    link = root / "usr/share/plymouth/themes/default.plymouth"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(f"/usr/share/plymouth/themes/{THEME}/{THEME}.plymouth")
    conf = root / "etc/plymouth/plymouthd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(f"[Daemon]\nTheme={THEME}\nShowDelay=0\n")
    files = subprocess.run(["find", ".", "-print0"], cwd=root, capture_output=True, check=True).stdout
    new_cpio = subprocess.run(["cpio", "--null", "-o", "-H", "newc", "--quiet"], input=files, cwd=root,
                              capture_output=True, check=True).stdout
    new_z = subprocess.run(["zstd", "-q", "-19", "-c"], input=new_cpio, capture_output=True, check=True).stdout
    initrd.write_bytes(head + new_z)
    shutil.rmtree(work)
    print(f"initrd : theme {THEME} pose, {len(data)} -> {initrd.stat().st_size} octets")


if __name__ == "__main__":
    main()
