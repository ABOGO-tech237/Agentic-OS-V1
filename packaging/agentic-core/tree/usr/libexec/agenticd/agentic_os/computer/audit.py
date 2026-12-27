# Journal d'audit Computer Use. GNU GPL v3.
"""Lignes JSON structurées, sans secret ni contenu de mot de passe."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..paths import data_dir
from ..redact import redact_obj, redact_text


def audit_path() -> Path:
    return data_dir() / "computer-audit.jsonl"


def write_audit(event: dict[str, Any]) -> dict[str, Any]:
    payload = redact_obj(dict(event))
    payload.setdefault("ts", time.time())
    if "detail" in payload and isinstance(payload["detail"], str):
        payload["detail"] = redact_text(payload["detail"])
    path = audit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return payload
