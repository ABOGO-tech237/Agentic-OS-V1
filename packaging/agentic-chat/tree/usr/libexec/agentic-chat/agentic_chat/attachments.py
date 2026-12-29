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


def _magic(header: bytes) -> str:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"GIF87a") or header.startswith(b"GIF89a"):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    if header.startswith(b"BM"):
        return "image/bmp"
    if header.startswith(b"%PDF"):
        return "application/pdf"
    return ""


def classify(path: Path, header: bytes | None = None) -> str:
    kind = _magic(header or b"")
    if kind.startswith("image/"):
        return "image"
    if kind == "application/pdf":
        return "document"
    suffix = path.suffix.lower()
    if header is None:
        if suffix in IMAGE_SUFFIXES:
            return "image"
        if suffix in TEXT_SUFFIXES:
            return "text"
        if suffix in {".pdf", ".odt", ".docx"}:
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
        if kind == "document" and mime != "application/pdf" and path.suffix.lower() != ".pdf":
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
