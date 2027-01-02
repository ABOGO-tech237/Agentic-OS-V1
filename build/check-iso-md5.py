#!/usr/bin/env python3
"""Contrôle de md5sum.txt dans l'ISO finale Agentic OS.

Lit md5sum.txt et le contenu des fichiers DANS l'ISO produite par xorriso,
sans extraction ni montage : xorriso donne la position (LBA) et la taille de
chaque fichier, puis le fichier ISO est lu directement à ces positions.

Échoue si :
  - l'ISO est illisible, ou xorriso échoue ;
  - md5sum.txt est absent, vide ou mal formé ;
  - un fichier listé est absent de l'ISO ;
  - une somme diffère ;
  - un fichier ordinaire de l'ISO n'est pas listé, hors exceptions.
  Un fichier d'au moins 4 Gio est réparti en plusieurs sections ISO 9660
  niveau 3 : les sections sont lues dans l'ordre et concaténées avant le MD5.

Exceptions (peuvent ne pas être listés) :
  - /md5sum.txt : la liste ne peut pas se contenir elle-même ; l'ISO source
    Xubuntu ne la liste pas non plus ;
  - /boot/grub/i386-pc/eltorito.img : image de démarrage BIOS El Torito,
    réécrite par xorriso (-boot-info-table --grub2-boot-info) après le calcul
    de md5sum.txt ; l'ISO source Xubuntu ne la liste pas.
  Si une exception est listée quand même, sa somme est vérifiée.

usage : check-iso-md5.py ISO [--md5sum-file LISTE]
        check-iso-md5.py --self-test
  --md5sum-file : liste de test lue sur le disque au lieu de celle de l'ISO.
GNU GPL v3.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MD5SUM = "/md5sum.txt"
EXEMPT = {"/md5sum.txt", "/boot/grub/i386-pc/eltorito.img"}
LINE_RE = re.compile(r"^([0-9a-f]{32})  (\./.*)$")
# « File data lba:  xt , Startlba , Blocks , Sectsize , 'chemin' »
SECTION_RE = re.compile(
    r"^File data lba:\s+(\d+)\s+,\s+(\d+)\s+,\s+(\d+)\s+,\s+(\d+)\s+,\s+'(.*)'$"
)


class CheckError(Exception):
    pass


def unescape(text: str) -> str:
    """Annule les échappements \\ooo et \\\\ de xorriso dans les chemins."""
    if "\\" not in text:
        return text
    data = text.encode("utf-8", "surrogateescape")
    raw = bytearray()
    i = 0
    while i < len(data):
        if data[i] == 0x5C and i + 1 < len(data):
            if all(0x30 <= c <= 0x37 for c in data[i + 1 : i + 4]) and i + 4 <= len(data):
                raw.append(int(data[i + 1 : i + 4], 8))
                i += 4
                continue
            raw.append(data[i + 1])
            i += 2
            continue
        raw.append(data[i])
        i += 1
    return raw.decode("utf-8", "surrogateescape")


def run_xorriso(iso: Path, *args: str) -> str:
    cmd = ["xorriso", "-abort_on", "FAILURE", "-return_with", "FAILURE", "32",
           "-indev", str(iso), *args]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise CheckError(
            f"lecture de l'ISO impossible (xorriso code {proc.returncode}) : "
            + (detail[-1] if detail else "sans message")
        )
    return proc.stdout.decode("utf-8", "surrogateescape")


def list_files(iso: Path) -> dict[str, list[tuple[int, int]]]:
    """Fichiers ordinaires de l'ISO : chemin -> sections (lba, taille)."""
    out = run_xorriso(iso, "-find", "/", "-type", "f", "-exec", "report_sections", "--")
    sections: dict[str, dict[int, tuple[int, int]]] = {}
    for line in out.splitlines():
        if not line.startswith("File data lba:"):
            continue
        m = SECTION_RE.match(line)
        if not m:
            raise CheckError(f"ligne xorriso illisible : {line!r}")
        xt, lba, blocks, size = (int(m.group(k)) for k in range(1, 5))
        path = unescape(m.group(5))
        extents = sections.setdefault(path, {})
        if xt in extents:
            raise CheckError(f"section en double dans l'ISO : {path} xt={xt}")
        extents[xt] = (lba, size)
    if not sections:
        raise CheckError("aucun fichier ordinaire lu dans l'ISO")
    files: dict[str, list[tuple[int, int]]] = {}
    for path, extents in sections.items():
        ordered = [extents[i] for i in range(len(extents))]
        if len(ordered) != len(extents) or any(i not in extents for i in range(len(extents))):
            raise CheckError(f"sections ISO non contiguës : {path}")
        files[path] = ordered
    return files


def read_range(fh, lba: int, size: int) -> bytes:
    fh.seek(lba * 2048)
    data = fh.read(size)
    if len(data) != size:
        raise CheckError("lecture tronquée dans l'ISO")
    return data


def read_file(fh, extents: list[tuple[int, int]]) -> bytes:
    return b"".join(read_range(fh, lba, size) for lba, size in extents)


def md5_extents(fh, extents: list[tuple[int, int]]) -> str:
    h = hashlib.md5()
    for lba, size in extents:
        fh.seek(lba * 2048)
        remaining = size
        while remaining:
            chunk = fh.read(min(remaining, 4 * 1024 * 1024))
            if not chunk:
                raise CheckError("lecture tronquée dans l'ISO")
            h.update(chunk)
            remaining -= len(chunk)
    return h.hexdigest()


def parse_list(text: str, errors: list[str]) -> dict[str, str]:
    listed: dict[str, str] = {}
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # fin de fichier après le dernier saut de ligne
    elif lines:
        errors.append(f"md5sum.txt : dernière ligne sans saut de ligne")
    for n, line in enumerate(lines, 1):
        m = LINE_RE.match(line)
        if not m:
            errors.append(f"md5sum.txt ligne {n} mal formée : {line!r}")
            continue
        path = m.group(2)[1:]  # « ./x » -> « /x »
        if path in listed:
            errors.append(f"md5sum.txt ligne {n} : chemin en double : .{path}")
            continue
        listed[path] = m.group(1)
    return listed


def check(iso: Path, md5_file: Path | None) -> int:
    errors: list[str] = []
    if not iso.is_file():
        print(f"check-iso-md5 : ISO absente ou non ordinaire : {iso}", file=sys.stderr)
        return 1
    try:
        files = list_files(iso)
        with iso.open("rb") as fh:
            if md5_file is not None:
                if not md5_file.is_file():
                    raise CheckError(f"liste de test absente : {md5_file}")
                raw = md5_file.read_bytes()
                origin = str(md5_file)
            else:
                if MD5SUM not in files:
                    raise CheckError("md5sum.txt absent de l'ISO")
                raw = read_file(fh, files[MD5SUM])
                origin = "md5sum.txt de l'ISO"
            if not raw.strip():
                raise CheckError(f"{origin} est vide")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("latin1")
                errors.append(f"{origin} n'est pas en UTF-8")
            listed = parse_list(text, errors)
            if not listed:
                raise CheckError(f"{origin} ne contient aucune entrée valide")

            ok = 0
            for path in sorted(listed):
                if path not in files:
                    errors.append(f"fichier listé absent de l'ISO : .{path}")
                    continue
                actual = md5_extents(fh, files[path])
                if actual != listed[path]:
                    errors.append(
                        f"somme différente : .{path} "
                        f"(listée {listed[path]}, dans l'ISO {actual})"
                    )
                else:
                    ok += 1
    except (CheckError, OSError) as exc:
        for e in errors:
            print(f"check-iso-md5 : {e}", file=sys.stderr)
        print(f"check-iso-md5 : {exc}", file=sys.stderr)
        return 1

    for path in sorted(files):
        if path not in listed and path not in EXEMPT:
            errors.append(f"fichier de l'ISO non listé dans md5sum.txt : .{path}")

    if errors:
        for e in errors:
            print(f"check-iso-md5 : {e}", file=sys.stderr)
        print(f"check-iso-md5 : ÉCHEC ({len(errors)} problème(s))", file=sys.stderr)
        return 1
    exempt_present = sorted(p for p in EXEMPT if p in files and p not in listed)
    print(
        f"check-iso-md5 : conforme, {ok} fichier(s) vérifié(s) dans {iso}"
        + (f", exceptions non listées : {' '.join('.' + p for p in exempt_present)}"
           if exempt_present else "")
    )
    return 0


def self_test() -> int:
    fails = 0

    def expect(name: str, want: int, rc: int) -> None:
        nonlocal fails
        status = "ok" if rc == want else "ÉCHEC"
        if rc != want:
            fails += 1
        print(f"check-iso-md5 autotest : {name} rc={rc} attendu={want} {status}")

    with tempfile.TemporaryDirectory(prefix="check-iso-md5-") as tmp:
        t = Path(tmp)
        tree = t / "arbre"
        (tree / "boot/grub/i386-pc").mkdir(parents=True)
        (tree / "casper").mkdir()
        (tree / ".disk").mkdir()
        (tree / "boot/grub/i386-pc/eltorito.img").write_bytes(b"E" * 2048)
        (tree / "boot/grub/i386-pc/eltorito.img.bak").write_bytes(b"voisin")
        (tree / "casper/vmlinuz").write_bytes(os.urandom(5000))
        (tree / ".disk/info").write_text("Agentic OS\n")
        (tree / "vide").write_bytes(b"")

        def rebuild_list(exclude_eltorito: bool = True) -> None:
            lines = []
            for p in sorted(tree.rglob("*")):
                if not p.is_file() or p.name == "md5sum.txt" and p.parent == tree:
                    continue
                rel = "./" + p.relative_to(tree).as_posix()
                if exclude_eltorito and rel == "./boot/grub/i386-pc/eltorito.img":
                    continue
                lines.append(f"{hashlib.md5(p.read_bytes()).hexdigest()}  {rel}")
            (tree / "md5sum.txt").write_text("\n".join(lines) + "\n")

        iso = t / "essai.iso"

        def make_iso() -> None:
            subprocess.run(
                ["xorriso", "-as", "mkisofs", "-R", "-J", "-iso-level", "3",
                 "-V", "ESSAI", "-o", str(iso), str(tree)],
                check=True, capture_output=True,
            )

        rebuild_list()
        make_iso()
        expect("ISO conforme", 0, check(iso, None))

        good = (tree / "md5sum.txt").read_text()

        (tree / "md5sum.txt").write_text(
            good.replace(hashlib.md5(b"Agentic OS\n").hexdigest(), "0" * 32))
        make_iso()
        expect("somme altérée", 1, check(iso, None))

        (tree / "md5sum.txt").write_text(
            "\n".join(l for l in good.splitlines() if not l.endswith("./casper/vmlinuz")) + "\n")
        make_iso()
        expect("ligne manquante (fichier non listé)", 1, check(iso, None))

        (tree / "md5sum.txt").write_text(good + f"{'1' * 32}  ./absent\n")
        make_iso()
        expect("fichier listé absent", 1, check(iso, None))

        (tree / "md5sum.txt").write_text("")
        make_iso()
        expect("liste vide", 1, check(iso, None))

        (tree / "md5sum.txt").write_text(good + "pas une ligne md5\n")
        make_iso()
        expect("liste mal formée", 1, check(iso, None))

        (tree / "md5sum.txt").write_text(
            good + f"{hashlib.md5(b'E' * 2048).hexdigest()}  ./boot/grub/i386-pc/eltorito.img\n")
        make_iso()
        expect("exception listée avec la bonne somme", 0, check(iso, None))

        (tree / "md5sum.txt").unlink()
        make_iso()
        expect("md5sum.txt absent", 1, check(iso, None))

        bad = t / "illisible.iso"
        bad.write_bytes(b"pas une ISO" * 100)
        expect("ISO illisible", 1, check(bad, None))
        expect("ISO absente", 1, check(t / "nulle-part.iso", None))

        rebuild_list()
        make_iso()
        ext = t / "liste-externe.txt"
        ext.write_text(good)
        expect("liste externe conforme", 0, check(iso, ext))
        expect("liste externe absente", 1, check(iso, t / "rien.txt"))

        gros = tree / "casper/gros.bin"
        with gros.open("wb") as handle:
            handle.truncate(4 * 1024 * 1024 * 1024 + 4096)
            handle.seek(4 * 1024 * 1024 * 1024)
            handle.write(b"FIN!")
        rebuild_list()
        make_iso()
        expect("fichier de plus de 4 Gio en plusieurs sections", 0, check(iso, None))
        gros.unlink()

    print(f"check-iso-md5 autotest : {fails} échec(s)")
    return 1 if fails else 0


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        return self_test()
    iso: Path | None = None
    md5_file: Path | None = None
    i = 0
    while i < len(argv):
        if argv[i] == "--md5sum-file" and i + 1 < len(argv):
            md5_file = Path(argv[i + 1])
            i += 2
        elif argv[i].startswith("-") or iso is not None:
            iso = None
            break
        else:
            iso = Path(argv[i])
            i += 1
    if iso is None:
        print(__doc__.split("usage : ")[1].split("GNU")[0].strip(), file=sys.stderr)
        return 2
    return check(iso, md5_file)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
