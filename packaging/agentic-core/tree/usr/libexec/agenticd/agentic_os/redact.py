# Masquage des secrets dans les journaux. GNU GPL v3.
"""Empêche une clé API d'apparaître dans un journal ou une réponse."""

from __future__ import annotations

import re
from typing import Any

_BEARER = re.compile(r"(?i)(bearer\s+)(\S+)")
_KEYISH = re.compile(
    r"(?i)((?:api[_-]?key|authorization|x-api-key|secret|token)\s*[:=]\s*)(\S+)"
)


def redact_text(text: str, extra: list[str] | None = None) -> str:
    if not text:
        return text
    out = _BEARER.sub(r"\1[secret]", text)
    out = _KEYISH.sub(r"\1[secret]", out)
    if extra:
        for item in extra:
            if item:
                out = out.replace(item, "[secret]")
    return out


def redact_obj(value: Any, extra: list[str] | None = None) -> Any:
    if isinstance(value, str):
        return redact_text(value, extra)
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in {"api_key", "apikey", "authorization", "secret", "token", "key"}:
                cleaned[key] = "[secret]"
            else:
                cleaned[key] = redact_obj(item, extra)
        return cleaned
    if isinstance(value, list):
        return [redact_obj(item, extra) for item in value]
    return value
