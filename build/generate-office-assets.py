#!/usr/bin/env python3
# Génère icônes PNG, modèles français et archive .oxt. GNU GPL v3.
"""Assets binaires d'Agentic Office, hors git."""

from __future__ import annotations

import struct
import sys
import zipfile
import zlib
from pathlib import Path
from xml.sax.saxutils import escape


def png(w: int, h: int, pixel) -> bytes:
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(pixel(x, y, w, h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def mark_docs(x: int, y: int, w: int, h: int) -> bytes:
    nx, ny = x / max(w - 1, 1), y / max(h - 1, 1)
    r, g, b, a = 20, 20, 24, 255
    if 0.25 < nx < 0.75 and 0.18 < ny < 0.82:
        r, g, b = 28, 28, 34
    if 0.32 < nx < 0.68 and ny in range(h) and any(
        abs(ny - line) < 0.025 for line in (0.34, 0.46, 0.58)
    ):
        r, g, b = 255, 42, 53
    return bytes((r, g, b, a))


def mark_sheets(x: int, y: int, w: int, h: int) -> bytes:
    nx, ny = x / max(w - 1, 1), y / max(h - 1, 1)
    r, g, b, a = 20, 20, 24, 255
    if 0.18 < nx < 0.82 and 0.22 < ny < 0.78:
        r, g, b = 28, 28, 34
        if abs(nx - 0.40) < 0.015 or abs(nx - 0.60) < 0.015:
            r, g, b = 255, 42, 53
        if abs(ny - 0.40) < 0.015 or abs(ny - 0.58) < 0.015:
            r, g, b = 255, 42, 53
    return bytes((r, g, b, a))


def mark_slides(x: int, y: int, w: int, h: int) -> bytes:
    nx, ny = x / max(w - 1, 1), y / max(h - 1, 1)
    r, g, b, a = 20, 20, 24, 255
    if 0.16 < nx < 0.84 and 0.24 < ny < 0.68:
        r, g, b = 28, 28, 34
    if 0.28 < nx < 0.62 and 0.38 < ny < 0.44:
        r, g, b = 255, 42, 53
    if 0.46 < nx < 0.54 and 0.68 < ny < 0.80:
        r, g, b = 255, 42, 53
    return bytes((r, g, b, a))


def mark_office(x: int, y: int, w: int, h: int) -> bytes:
    nx, ny = x / max(w - 1, 1), y / max(h - 1, 1)
    r, g, b, a = 20, 20, 24, 255
    dx, dy = nx - 0.5, ny - 0.5
    if 0.18 < (dx * dx + dy * dy) ** 0.5 < 0.32:
        r, g, b = 255, 42, 53
    return bytes((r, g, b, a))


ODF_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">
  <manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>
  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>
</manifest:manifest>
"""

STYLES = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 office:version="1.2">
  <office:styles/>
</office:document-styles>
"""

META = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" office:version="1.2">
  <office:meta>
    <meta:generator>Agentic Office 2.4.1</meta:generator>
    <meta:initial-creator>Agentic OS</meta:initial-creator>
  </office:meta>
</office:document-meta>
"""


def odf_package(path: Path, mime: str, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", mime, compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/manifest.xml", ODF_MANIFEST.format(mime=mime))
        archive.writestr("styles.xml", STYLES)
        archive.writestr("meta.xml", META)
        archive.writestr("content.xml", content)


def writer_content(title: str, paragraphs: list[str], table: list[list[str]] | None = None) -> str:
    body = [f'<text:h text:outline-level="1">{escape(title)}</text:h>']
    for para in paragraphs:
        body.append(f"<text:p>{escape(para)}</text:p>")
    if table:
        rows = []
        for row in table:
            cells = "".join(
                f'<table:table-cell office:value-type="string"><text:p>{escape(cell)}</text:p></table:table-cell>'
                for cell in row
            )
            rows.append(f"<table:table-row>{cells}</table:table-row>")
        body.append(
            '<table:table table:name="Tableau1">'
            + "".join(rows)
            + "</table:table>"
        )
    inner = "\n    ".join(body)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
 xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 office:version="1.2">
  <office:body>
    <office:text>
    {inner}
    </office:text>
  </office:body>
</office:document-content>
"""


def calc_content(title: str, rows: list[list[str]]) -> str:
    xml_rows = []
    for row in rows:
        cells = "".join(
            f'<table:table-cell office:value-type="string"><text:p>{escape(cell)}</text:p></table:table-cell>'
            for cell in row
        )
        xml_rows.append(f"<table:table-row>{cells}</table:table-row>")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
 xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 office:version="1.2">
  <office:body>
    <office:spreadsheet>
      <table:table table:name="{escape(title)}">
        {''.join(xml_rows)}
      </table:table>
    </office:spreadsheet>
  </office:body>
</office:document-content>
"""


def impress_content(slides: list[tuple[str, list[str]]]) -> str:
    pages = []
    for index, (title, bullets) in enumerate(slides, start=1):
        items = "".join(f"<text:p>{escape(item)}</text:p>" for item in bullets)
        pages.append(
            f'<draw:page draw:name="Diapo{index}">'
            f'<draw:frame svg:width="24cm" svg:height="2cm" svg:x="1.5cm" svg:y="1.2cm">'
            f"<draw:text-box><text:p>{escape(title)}</text:p></draw:text-box></draw:frame>"
            f'<draw:frame svg:width="24cm" svg:height="12cm" svg:x="1.5cm" svg:y="4cm">'
            f"<draw:text-box>{items}</draw:text-box></draw:frame>"
            f"</draw:page>"
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
 xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 office:version="1.2">
  <office:body>
    <office:presentation>
      {''.join(pages)}
    </office:presentation>
  </office:body>
</office:document-content>
"""


def write_templates(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    odf_package(
        dest / "rapport-structure.ott",
        "application/vnd.oasis.opendocument.text-template",
        writer_content(
            "Rapport structuré",
            [
                "Objet du rapport et destinataire.",
                "Contexte, méthode, résultats et recommandations.",
            ],
            [["Rubrique", "Contenu"], ["Contexte", ""], ["Décision", ""]],
        ),
    )
    odf_package(
        dest / "cv-moderne.ott",
        "application/vnd.oasis.opendocument.text-template",
        writer_content(
            "CV moderne",
            [
                "Prénom Nom — Métier",
                "ville@exemple.fr · 06 00 00 00 00 · Ville",
                "Expérience, formation et compétences.",
            ],
        ),
    )
    odf_package(
        dest / "facture-devis.ott",
        "application/vnd.oasis.opendocument.text-template",
        writer_content(
            "Facture / devis",
            ["Émetteur, client, date et numéro de pièce."],
            [
                ["Désignation", "Qté", "Prix HT", "Total HT"],
                ["Prestation", "1", "0,00 €", "0,00 €"],
                ["TVA 20 %", "", "", "0,00 €"],
                ["Total TTC", "", "", "0,00 €"],
            ],
        ),
    )
    odf_package(
        dest / "suivi-budget.ots",
        "application/vnd.oasis.opendocument.spreadsheet-template",
        calc_content(
            "Budget",
            [
                ["Poste", "Prévu", "Réel", "Écart"],
                ["Recettes", "0", "0", "=C2-B2"],
                ["Dépenses", "0", "0", "=C3-B3"],
                ["Solde", "=B2-B3", "=C2-C3", "=C4-B4"],
            ],
        ),
    )
    odf_package(
        dest / "presentation-sobre.otp",
        "application/vnd.oasis.opendocument.presentation-template",
        impress_content(
            [
                ("Titre de la présentation", ["Sous-titre", "Auteur · Date"]),
                ("Ordre du jour", ["Contexte", "Proposition", "Décision"]),
                ("Merci", ["Questions"]),
            ]
        ),
    )


def write_icons(hicolor: Path, extension_icons: Path) -> None:
    mapping = {
        "agentic-docs.png": mark_docs,
        "agentic-sheets.png": mark_sheets,
        "agentic-slides.png": mark_slides,
    }
    for size in (48, 128):
        dest = hicolor / f"{size}x{size}/apps"
        dest.mkdir(parents=True, exist_ok=True)
        for name, marker in mapping.items():
            (dest / name).write_bytes(png(size, size, marker))
    extension_icons.mkdir(parents=True, exist_ok=True)
    (extension_icons / "agentic-office.png").write_bytes(png(24, 24, mark_office))


def build_oxt(extension_src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(extension_src.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(extension_src).as_posix())


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        print(
            "usage: generate-office-assets.py HICOLOR TEMPLATES EXTENSION_SRC OXT",
            file=sys.stderr,
        )
        return 2
    hicolor, templates, extension_src, oxt = (Path(item) for item in argv[1:])
    write_icons(hicolor, extension_src / "icons")
    write_templates(templates)
    build_oxt(extension_src, oxt)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
