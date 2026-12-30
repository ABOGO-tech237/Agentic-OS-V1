#!/usr/bin/python3
# Point d'entrée de l'assistant de premier démarrage. GNU GPL v3.
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import os

from agentic_welcome import VERSION

# GTK parle à AT-SPI par D-Bus sur le thread principal. Si ce bus ne
# répond pas, l'attente par défaut est 25 s et retient idle_add.
os.environ.setdefault("NO_AT_BRIDGE", "1")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    if "--version" in args or "-v" in args:
        print(f"agentic-welcome {VERSION}")
        return 0
    from agentic_welcome.app import main as app_main

    return app_main(args)


if __name__ == "__main__":
    sys.exit(main())
