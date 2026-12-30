# Horodatage du test de connexion. GNU GPL v3.
"""Journalise le parcours de la réponse si AGENTIC_WELCOME_TRACE=1."""

from __future__ import annotations

import os
import sys
import time

_START = time.monotonic()


def trace(step: str) -> None:
    if os.environ.get("AGENTIC_WELCOME_TRACE") != "1":
        return
    elapsed = time.monotonic() - _START
    print(f"agentic-welcome-trace {elapsed:.3f}s {step}", file=sys.stderr, flush=True)
