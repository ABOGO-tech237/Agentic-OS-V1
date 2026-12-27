# Panneau latéral Agentic IA. GNU GPL v3.
"""Fabrique de panneau Sidebar pour Docs, Sheets et Slides."""

from __future__ import annotations

from typing import Any

import unohelper  # type: ignore
from com.sun.star.awt import XActionListener  # type: ignore
from com.sun.star.lang import XServiceInfo  # type: ignore
from com.sun.star.ui import XToolPanel, XUIElement, XUIElementFactory  # type: ignore
from com.sun.star.ui.UIElementType import TOOLPANEL  # type: ignore

FACTORY_IMPLE = "org.agentic.office.PanelFactory"
FACTORY_SERVICE = "org.agentic.office.PanelFactory"

BUTTONS = {
    "writer": (
        ("docs.write", "Rédiger"),
        ("docs.rewrite", "Reformuler"),
        ("docs.summarize", "Résumer"),
        ("docs.proofread", "Corriger"),
        ("docs.structure", "Structurer"),
        ("settings", "Réglages"),
    ),
    "calc": (
        ("sheets.formula", "Formule"),
        ("sheets.explain", "Expliquer"),
        ("sheets.analyze", "Analyser"),
        ("settings", "Réglages"),
    ),
    "impress": (
        ("slides.outline", "Plan"),
        ("slides.build", "Diapositives"),
        ("settings", "Réglages"),
    ),
}


def buttons_for(kind: str) -> tuple[tuple[str, str], ...]:
    return BUTTONS.get(kind, BUTTONS["writer"])


def _document_kind(frame: Any) -> str:
    try:
        import uno  # type: ignore

        ctx = uno.getComponentContext()
        manager = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.ModuleManager", ctx
        )
        module = str(manager.identify(frame) or "")
        if module == "com.sun.star.sheet.SpreadsheetDocument":
            return "calc"
        if module == "com.sun.star.presentation.PresentationDocument":
            return "impress"
        if module == "com.sun.star.text.TextDocument":
            return "writer"
    except Exception:
        pass
    try:
        controller = frame.getController()
        model = controller.getModel()
        if model.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
            return "calc"
        if model.supportsService("com.sun.star.presentation.PresentationDocument"):
            return "impress"
    except Exception:
        pass
    return "writer"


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
        if frame is None or parent is None:
            return None
        return AgenticUIElement(self.ctx, frame, parent, url)


class AgenticToolPanel(unohelper.Base, XToolPanel):
    def __init__(self, window: Any) -> None:
        self.Window = window

    def createAccessible(self, parent: Any) -> Any:  # noqa: N802
        return self.Window

    def getHeightForWidth(self, width: int) -> Any:  # noqa: N802
        from com.sun.star.ui import LayoutSize  # type: ignore

        size = LayoutSize()
        size.Minimum = 220
        size.Maximum = 480
        size.Preferred = 320
        return size

    # LibreOffice appelle aussi les accesseurs XSidebarPanel par nom de méthode.
    def getWindow(self) -> Any:  # noqa: N802
        return self.Window


class AgenticUIElement(unohelper.Base, XUIElement):
    def __init__(self, ctx: Any, frame: Any, parent: Any, url: str) -> None:
        self.ctx = ctx
        self.Frame = frame
        self.ResourceURL = url
        self.Type = TOOLPANEL
        self._parent = parent
        self._window = None
        self._panel = None

    def getFrame(self) -> Any:  # noqa: N802
        return self.Frame

    def getResourceURL(self) -> str:  # noqa: N802
        return self.ResourceURL

    def getType(self) -> int:  # noqa: N802
        return int(TOOLPANEL)

    def getRealInterface(self) -> Any:  # noqa: N802
        if self._panel is None:
            try:
                self._window = _build_window(self.ctx, self._parent, self.Frame)
                self._panel = AgenticToolPanel(self._window)
            except Exception:
                raise
        return self._panel

    def dispose(self) -> None:
        window = self._window
        self._window = None
        self._panel = None
        if window is not None:
            try:
                window.dispose()
            except Exception:
                pass

    def addEventListener(self, listener: Any) -> None:  # noqa: N802
        return

    def removeEventListener(self, listener: Any) -> None:  # noqa: N802
        return


def _build_window(ctx: Any, parent: Any, frame: Any) -> Any:
    from com.sun.star.awt.PosSize import POSSIZE  # type: ignore

    kind = _document_kind(frame)
    buttons = buttons_for(kind)
    smgr = ctx.ServiceManager
    dialog = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", ctx)
    model = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", ctx)
    dialog.setModel(model)
    model.setPropertyValue("Width", 140)
    model.setPropertyValue("Height", 40 + len(buttons) * 22)
    title = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
    title.setPropertyValue("Label", "Agentic IA")
    model.insertByName("title", title)
    for command, label in buttons:
        button = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
        button.setPropertyValue("Label", label)
        model.insertByName(command.replace(".", "_"), button)
    toolkit = smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
    dialog.createPeer(toolkit, parent)
    dialog.getControl("title").setPosSize(8, 6, 124, 14, POSSIZE)
    for index, (command, _label) in enumerate(buttons):
        control = dialog.getControl(command.replace(".", "_"))
        control.setPosSize(8, 26 + index * 22, 124, 18, POSSIZE)
        control.addActionListener(_Click(ctx, command))
        control.setVisible(True)
    dialog.setVisible(True)
    return dialog


class _Click(unohelper.Base, XActionListener):
    def __init__(self, ctx: Any, command: str) -> None:
        self.ctx = ctx
        self.command = command

    def disposing(self, event: Any) -> None:
        return

    def actionPerformed(self, event: Any) -> None:  # noqa: N802
        from .runtime import run_command

        run_command(self.ctx, self.command)
