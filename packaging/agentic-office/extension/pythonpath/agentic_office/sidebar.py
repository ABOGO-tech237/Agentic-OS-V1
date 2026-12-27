# Panneau latéral Agentic IA. GNU GPL v3.
"""Fabrique de panneau Sidebar pour Docs, Sheets et Slides."""

from __future__ import annotations

from typing import Any

import unohelper  # type: ignore
from com.sun.star.lang import XServiceInfo  # type: ignore
from com.sun.star.ui import XUIElementFactory  # type: ignore

FACTORY_IMPLE = "org.agentic.office.PanelFactory"
FACTORY_SERVICE = "org.agentic.office.PanelFactory"

BUTTONS = (
    ("docs.write", "Rédiger"),
    ("docs.rewrite", "Reformuler"),
    ("docs.summarize", "Résumer"),
    ("docs.proofread", "Corriger"),
    ("docs.structure", "Structurer"),
    ("sheets.formula", "Formule"),
    ("sheets.explain", "Expliquer"),
    ("sheets.analyze", "Analyser"),
    ("slides.outline", "Plan"),
    ("slides.build", "Diapositives"),
    ("settings", "Réglages"),
)


class PanelFactory(unohelper.Base, XUIElementFactory, XServiceInfo):
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx

    def getImplementationName(self) -> str:  # noqa: N802
        return FACTORY_IMPLE

    def supportsService(self, name: str) -> bool:  # noqa: N802
        return name == FACTORY_SERVICE

    def getSupportedServiceNames(self) -> tuple[str, ...]:  # noqa: N802
        return (FACTORY_SERVICE,)

    def createUIElement(self, url: str, args: Any) -> Any:  # noqa: N802
        parent = None
        frame = None
        for item in args or ():
            name = getattr(item, "Name", "")
            if name == "ParentWindow":
                parent = item.Value
            elif name == "Frame":
                frame = item.Value
        window = _build_window(self.ctx, parent, frame)
        return AgenticPanel(self.ctx, frame, window)


class AgenticPanel(unohelper.Base):
    def __init__(self, ctx: Any, frame: Any, window: Any) -> None:
        self.ctx = ctx
        self.frame = frame
        self.window = window

    def getRealInterface(self) -> Any:  # noqa: N802
        return self

    def getResourceURL(self) -> str:  # noqa: N802
        return "private:resource/toolpanel/AgenticOfficePanelFactory/AgenticOfficePanel"

    def getType(self) -> int:  # noqa: N802
        return 0

    def getFrame(self) -> Any:  # noqa: N802
        return self.frame

    def getSubElement(self) -> Any:  # noqa: N802
        return None

    def dispose(self) -> None:
        try:
            self.window.dispose()
        except Exception:
            pass

    def addEventListener(self, listener: Any) -> None:  # noqa: N802
        return

    def removeEventListener(self, listener: Any) -> None:  # noqa: N802
        return

    def getWindow(self) -> Any:  # noqa: N802
        return self.window

    def createAccessible(self, parent: Any) -> Any:  # noqa: N802
        return self.window

    def getHeightForWidth(self, width: int) -> Any:  # noqa: N802
        from com.sun.star.ui import LayoutSize  # type: ignore

        size = LayoutSize()
        size.Minimum = 280
        size.Maximum = 400
        size.Preferred = 320
        return size

    def setVisible(self, visible: bool) -> None:  # noqa: N802
        try:
            self.window.setVisible(visible)
        except Exception:
            pass


def _build_window(ctx: Any, parent: Any, frame: Any) -> Any:
    from com.sun.star.awt.PosSize import POSSIZE  # type: ignore

    smgr = ctx.ServiceManager
    dialog = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", ctx)
    model = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", ctx)
    dialog.setModel(model)
    model.setPropertyValue("Width", 120)
    model.setPropertyValue("Height", 220)
    title = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
    title.setPropertyValue("Label", "Agentic IA")
    model.insertByName("title", title)
    for index, (command, label) in enumerate(BUTTONS):
        button = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
        button.setPropertyValue("Label", label)
        model.insertByName(command.replace(".", "_"), button)
    toolkit = smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
    dialog.createPeer(toolkit, parent)
    dialog.getControl("title").setPosSize(6, 4, 108, 12, POSSIZE)
    for index, (command, _label) in enumerate(BUTTONS):
        control = dialog.getControl(command.replace(".", "_"))
        control.setPosSize(6, 20 + index * 16, 108, 14, POSSIZE)
        control.addActionListener(_Click(ctx, command))
        control.setVisible(True)
    dialog.setVisible(True)
    return dialog


class _Click(unohelper.Base):
    def __init__(self, ctx: Any, command: str) -> None:
        self.ctx = ctx
        self.command = command

    def disposing(self, event: Any) -> None:
        return

    def actionPerformed(self, event: Any) -> None:  # noqa: N802
        from .runtime import run_command

        run_command(self.ctx, self.command)
