# -*- coding: utf-8 -*-
# Point d'entrée Python-UNO de l'extension Agentic Office. GNU GPL v3.
from __future__ import annotations

import sys
from pathlib import Path

import unohelper  # type: ignore

ROOT = Path(__file__).resolve().parent
for candidate in (ROOT / "pythonpath", ROOT):
    text = str(candidate)
    if candidate.is_dir() and text not in sys.path:
        sys.path.insert(0, text)

from agentic_office.protocol import (  # noqa: E402
    IMPLE_NAME,
    SERVICE_NAME,
    AgenticDispatch,
)
from agentic_office.sidebar import (  # noqa: E402
    FACTORY_IMPLE,
    FACTORY_SERVICE,
    PanelFactory,
)

g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(
    AgenticDispatch, IMPLE_NAME, (SERVICE_NAME, IMPLE_NAME)
)
g_ImplementationHelper.addImplementation(
    PanelFactory, FACTORY_IMPLE, (FACTORY_SERVICE,)
)
