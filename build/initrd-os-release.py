#!/usr/bin/env python3
"""Remplace la copie d'os-release de l'initrd live (casper/initrd).

L'initrd live d'Ubuntu est une suite d'archives cpio : microcodes non
compressés, puis un segment zstd. Comme plymouth-initrd.py, on ne réécrit
que ce dernier segment. L'initrd contient etc/os-release (fichier réel dans
l'initrd) ; on y écrit le contenu de OS_RELEASE.

Usage : initrd-os-release.py INITRD OS_RELEASE
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def cpio_end(data, p):
    # Même découpage que build/plymouth-initrd.py.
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
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    initrd, src = Path(sys.argv[1]), Path(sys.argv[2])
    data = initrd.read_bytes()
    p = 0
    while p < len(data) and data[p:p + 6] == b"070701":
        p = cpio_end(data, p)
        while p < len(data) and data[p] == 0:
            p += 1
    if data[p:p + 4] != b"\x28\xb5\x2f\xfd":
        raise SystemExit("segment zstd introuvable dans l'initrd")
    head, zseg = data[:p], data[p:]
    work = Path(tempfile.mkdtemp(prefix="agentic-initrd-osr-"))
    root = work / "root"
    root.mkdir()
    cpio = subprocess.run(["zstd", "-dc"], input=zseg, capture_output=True, check=True).stdout
    subprocess.run(["cpio", "-idm", "--quiet"], input=cpio, cwd=root, check=True)
    target = root / "etc/os-release"
    if not target.exists() and not target.is_symlink():
        raise SystemExit("initrd live : etc/os-release absent, rien remplacé")
    before = target.read_bytes() if target.is_file() else b""
    if target.is_symlink():
        target.unlink()
    shutil.copyfile(src, target)
    os.chmod(target, 0o644)
    files = subprocess.run(["find", ".", "-print0"], cwd=root, capture_output=True, check=True).stdout
    new_cpio = subprocess.run(["cpio", "--null", "-o", "-H", "newc", "--quiet"], input=files, cwd=root,
                              capture_output=True, check=True).stdout
    new_z = subprocess.run(["zstd", "-q", "-19", "-c"], input=new_cpio, capture_output=True, check=True).stdout
    initrd.write_bytes(head + new_z)
    shutil.rmtree(work)
    print(f"initrd live : os-release remplacé ({len(before)} -> {src.stat().st_size} octets), "
          f"initrd {len(data)} -> {initrd.stat().st_size} octets")


if __name__ == "__main__":
    main()
