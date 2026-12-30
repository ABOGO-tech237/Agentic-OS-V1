# Horodatage du démarrage d'Agentic Chat. GNU GPL v3.
"""Journalise les étapes de démarrage si AGENTIC_CHAT_TRACE=1."""

from __future__ import annotations

import os
import sys
import time

_START = time.monotonic()


def trace(step: str) -> None:
    if os.environ.get("AGENTIC_CHAT_TRACE") != "1":
        return
    elapsed = time.monotonic() - _START
    print(f"agentic-chat-trace {elapsed:.3f}s {step}", file=sys.stderr, flush=True)
