#!/usr/bin/python3
# Point d'entrée d'Agentic Chat. GNU GPL v3.
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentic_chat import VERSION

# GTK parle à AT-SPI par D-Bus sur le thread principal. Si ce bus ne
# répond pas, present() peut bloquer une trentaine de secondes.
os.environ.setdefault("NO_AT_BRIDGE", "1")
if os.environ.get("AGENTIC_FAULTHANDLER") == "1":
    import faulthandler

    faulthandler.enable()
    faulthandler.dump_traceback_later(5, repeat=True)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    if "--version" in args or "-v" in args:
        print(f"agentic-chat {VERSION}")
        return 0
    from agentic_chat.trace import trace

    trace("début de main")
    from agentic_chat.app import main as app_main

    return app_main(args)


if __name__ == "__main__":
    sys.exit(main())
