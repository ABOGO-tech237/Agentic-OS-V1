# Découpe du texte en prose et blocs de code. GNU GPL v3.
"""Rendu simple, sans moteur Markdown complet."""

from __future__ import annotations

import re
from typing import Any

FENCE = re.compile(r"```([A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL)


def split_blocks(text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    cursor = 0
    for match in FENCE.finditer(text or ""):
        if match.start() > cursor:
            prose = text[cursor : match.start()]
            if prose:
                blocks.append({"type": "prose", "text": prose})
        blocks.append(
            {
                "type": "code",
                "language": match.group(1) or "",
                "text": match.group(2).rstrip("\n"),
            }
        )
        cursor = match.end()
    tail = (text or "")[cursor:]
    if tail:
        blocks.append({"type": "prose", "text": tail})
    if not blocks:
        blocks.append({"type": "prose", "text": text or ""})
    return blocks
