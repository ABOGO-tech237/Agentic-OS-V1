#!/usr/bin/python3
# Point d'entrée d'agenticd. GNU GPL v3.
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentic_os.cli import main

if __name__ == "__main__":
    sys.exit(main())
