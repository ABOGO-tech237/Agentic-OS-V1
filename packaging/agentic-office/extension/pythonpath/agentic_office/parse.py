# Extraction des réponses du modèle. GNU GPL v3.
"""JSON tolérant et formules de tableur."""

from __future__ import annotations

import json
import re
from typing import Any

from .errors import OfficeError

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any:
    raw = (text or "").strip()
    if not raw:
        raise OfficeError("Le modèle n’a renvoyé aucun contenu.", code="reponse")
    fenced = _FENCE.search(raw)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except json.JSONDecodeError as exc:
                raise OfficeError(
                    "La réponse du modèle n’est pas un JSON exploitable.",
                    code="reponse",
                ) from exc
        raise OfficeError(
            "La réponse du modèle n’est pas un JSON exploitable.",
            code="reponse",
        )


def extract_formula(text: str) -> str:
    raw = (text or "").strip()
    if raw.startswith("{"):
        data = extract_json(raw)
        if isinstance(data, dict) and data.get("formula"):
            raw = str(data["formula"]).strip()
    for line in raw.splitlines():
        candidate = line.strip().strip("`")
        if candidate.startswith("="):
            return candidate
    if raw.startswith("="):
        return raw.splitlines()[0].strip()
    raise OfficeError("Aucune formule n’a été produite.", code="formule")
