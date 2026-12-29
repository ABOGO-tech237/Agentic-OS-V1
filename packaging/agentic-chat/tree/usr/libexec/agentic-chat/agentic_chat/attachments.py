# Pièces jointes texte et captures. GNU GPL v3.
"""Lit un fichier local et prépare l'objet envoyé au daemon."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from .errors import ChatError

TEXT_SUFFIXES = {
    ".txt",
    ".md",
    ".rst",
    ".csv",
    ".json",
    ".toml",
    ".yml",
    ".yaml",
    ".py",
    ".sh",
    ".xml",
    ".html",
    ".css",
    ".js",
    ".c",
    ".h",
    ".cpp",
    ".rs",
    ".go",
    ".java",
}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MAX_TEXT = 400_000
MAX_IMAGE = 4_000_000
MAX_OFFICE_UNCOMPRESSED = 20_000_000
MAX_OFFICE_RATIO = 100
MAX_OFFICE_ENTRIES = 256


def _magic(header: bytes) -> str:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"GIF87a") or header.startswith(b"GIF89a"):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    if len(header) >= 14 and header.startswith(b"BM"):
        declared = int.from_bytes(header[2:6], "little")
        reserved = header[6:10]
        offset = int.from_bytes(header[10:14], "little")
        if declared >= 14 and reserved == b"\x00\x00\x00\x00" and offset >= 14:
            return "image/bmp"
    if header.startswith(b"%PDF"):
        return "application/pdf"
    return ""


def _office_text(path: Path) -> str:
    import zipfile
    from xml.etree import ElementTree

    member = "content.xml" if path.suffix.lower() == ".odt" else "word/document.xml"
    try:
        with zipfile.ZipFile(path) as archive:
            total = 0
            compressed = 0
            entries = archive.infolist()
            if len(entries) > MAX_OFFICE_ENTRIES:
                raise ChatError(
                    f"Le document {path.name} contient trop d'entrées.",
                    code="piece",
                )
            for info in entries:
                size = max(info.file_size, 0)
                packed = max(info.compress_size, 0)
                total += size
                compressed += packed
                if size > MAX_OFFICE_UNCOMPRESSED or total > MAX_OFFICE_UNCOMPRESSED:
                    raise ChatError(
                        f"Le document {path.name} est trop volumineux une fois décompressé.",
                        code="piece",
                    )
                if packed > 0 and size > 1_000_000 and (size / packed) > MAX_OFFICE_RATIO:
                    raise ChatError(
                        f"Le document {path.name} a un taux de compression refusé.",
                        code="piece",
                    )
            if compressed > 0 and total > 1_000_000 and (total / compressed) > MAX_OFFICE_RATIO:
                raise ChatError(
                    f"Le document {path.name} a un taux de compression refusé.",
                    code="piece",
                )
            info = archive.getinfo(member)
            if info.file_size > MAX_OFFICE_UNCOMPRESSED:
                raise ChatError(
                    f"Le document {path.name} est trop volumineux une fois décompressé.",
                    code="piece",
                )
            raw = archive.read(member)
            if len(raw) > MAX_OFFICE_UNCOMPRESSED:
                raise ChatError(
                    f"Le document {path.name} est trop volumineux une fois décompressé.",
                    code="piece",
                )
    except ChatError:
        raise
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise ChatError(
            f"Le document {path.name} n'est pas lisible en texte. "
            "Joignez un fichier texte, Markdown ou une capture.",
            code="piece",
        ) from exc
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ChatError(
            f"Le document {path.name} n'est pas lisible en texte.",
            code="piece",
        ) from exc
    parts = [node.text.strip() for node in root.iter() if node.text and node.text.strip()]
    if not parts:
        raise ChatError(f"Le document {path.name} ne contient pas de texte.", code="piece")
    return "\n".join(parts)


def classify(path: Path, header: bytes | None = None) -> str:
    suffix = path.suffix.lower()
    # Un suffixe texte passe avant la signature : « BM… » dans un .txt reste du texte.
    if suffix in TEXT_SUFFIXES and (header is None or b"\x00" not in (header or b"")):
        return "text"
    kind = _magic(header or b"")
    if kind.startswith("image/"):
        return "image"
    if kind == "application/pdf":
        return "document"
    if (header or b"").startswith(b"PK") and suffix in {".odt", ".docx"}:
        return "document"
    if header is None:
        if suffix in IMAGE_SUFFIXES:
            return "image"
        if suffix in TEXT_SUFFIXES:
            return "text"
        if suffix in {".pdf", ".odt", ".docx"}:
            return "document"
    if suffix in {".odt", ".docx"}:
        return "document"
    if suffix in TEXT_SUFFIXES and (header is None or b"\x00" not in header):
        return "text"
    return "inconnu"


def load_attachment(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise ChatError(f"Fichier introuvable : {path.name}.", code="piece")
    size = path.stat().st_size
    with path.open("rb") as handle:
        header = handle.read(16)
    kind = classify(path, header)
    mime = _magic(header)
    if kind == "image":
        if size > MAX_IMAGE:
            raise ChatError(
                f"La capture {path.name} est trop volumineuse.",
                code="piece",
            )
        data = path.read_bytes()
        return {
            "name": path.name,
            "mime": mime or "image/png",
            "image_b64": base64.b64encode(data).decode("ascii"),
            "kind": "image",
        }
    if kind in {"text", "document"}:
        if size > MAX_TEXT * 4:
            raise ChatError(
                f"Le fichier {path.name} est trop volumineux.",
                code="piece",
            )
        if kind == "document" and path.suffix.lower() in {".odt", ".docx"}:
            text = _office_text(path)
        elif kind == "document" and mime != "application/pdf" and path.suffix.lower() != ".pdf":
            raw = path.read_bytes()
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ChatError(
                    f"Le document {path.name} n'est pas lisible en texte. "
                    "Joignez un fichier texte, Markdown ou une capture.",
                    code="piece",
                ) from exc
        else:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise ChatError(
                    f"Le fichier {path.name} n'est pas un texte UTF-8.",
                    code="piece",
                ) from exc
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + "\n[… fichier tronqué …]"
        return {
            "name": path.name,
            "mime": mime or "text/plain",
            "text": text,
            "kind": "text",
        }
    raise ChatError(
        f"Type de fichier non pris en charge : {path.name}. "
        "Joignez un texte, un document lisible ou une capture d'écran.",
        code="piece",
    )
