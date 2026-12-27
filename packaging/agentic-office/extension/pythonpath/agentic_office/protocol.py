# ProtocolHandler Agentic IA. GNU GPL v3.
"""Dispatch des URL org.agentic.office:*."""

from __future__ import annotations

from typing import Any

import unohelper  # type: ignore
from com.sun.star.frame import XDispatch, XDispatchProvider  # type: ignore
from com.sun.star.lang import XInitialization, XServiceInfo  # type: ignore

from .runtime import run_command

IMPLE_NAME = "org.agentic.office.ProtocolHandler"
SERVICE_NAME = "com.sun.star.frame.ProtocolHandler"
PROTOCOL = "org.agentic.office:"

COMMAND_MAP = {
    "docs.write": "docs.write",
    "docs.rewrite": "docs.rewrite",
    "docs.summarize": "docs.summarize",
    "docs.proofread": "docs.proofread",
    "docs.structure": "docs.structure",
    "sheets.formula": "sheets.formula",
    "sheets.explain": "sheets.explain",
    "sheets.analyze": "sheets.analyze",
    "slides.outline": "slides.outline",
    "slides.build": "slides.build",
    "panel": "panel",
    "settings": "settings",
}


class AgenticDispatch(unohelper.Base, XDispatch, XDispatchProvider, XInitialization, XServiceInfo):
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.frame = None

    def initialize(self, objects: Any) -> None:
        if objects:
            self.frame = objects[0]

    def getImplementationName(self) -> str:  # noqa: N802
        return IMPLE_NAME

    def supportsService(self, name: str) -> bool:  # noqa: N802
        return name == SERVICE_NAME

    def getSupportedServiceNames(self) -> tuple[str, ...]:  # noqa: N802
        return (SERVICE_NAME,)

    def queryDispatch(self, url: Any, target: str, flags: int) -> Any:  # noqa: N802
        if getattr(url, "Protocol", "") == PROTOCOL and url.Path in COMMAND_MAP:
            return self
        return None

    def queryDispatches(self, requests: Any) -> tuple[Any, ...]:  # noqa: N802
        return tuple(
            self.queryDispatch(item.FeatureURL, item.FrameName, item.SearchFlags)
            for item in requests
        )

    def dispatch(self, url: Any, args: Any) -> None:
        name = COMMAND_MAP.get(getattr(url, "Path", ""), "")
        if name:
            run_command(self.ctx, name)

    def addStatusListener(self, listener: Any, url: Any) -> None:  # noqa: N802
        return

    def removeStatusListener(self, listener: Any, url: Any) -> None:  # noqa: N802
        return
