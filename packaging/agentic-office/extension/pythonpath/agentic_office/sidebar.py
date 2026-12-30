# Panneau latéral Agentic IA — Design système Braise. GNU GPL v3.
"""Fabrique de panneau Sidebar intégré pour Agentic Docs, Sheets et Slides."""

from __future__ import annotations

from typing import Any

from .panel_state import busy_controls

import unohelper  # type: ignore
from com.sun.star.awt import XActionListener, XWindowListener  # type: ignore
from com.sun.star.lang import XComponent, XServiceInfo  # type: ignore
from com.sun.star.ui import XSidebarPanel, XToolPanel, XUIElement, XUIElementFactory  # type: ignore
from com.sun.star.ui.UIElementType import TOOLPANEL  # type: ignore

FACTORY_IMPLE = "org.agentic.office.PanelFactory"
FACTORY_SERVICE = "org.agentic.office.PanelFactory"

# Palette Braise unifiée
COLOR_PANEL_BG = 0x1C1C22
COLOR_SURFACE = 0x2A2A33
COLOR_FG = 0xECECF1
COLOR_MUTED = 0x9A9AA3
COLOR_ACCENT = 0xFF2A35
COLOR_BORDER = 0x2A2A33
COLOR_ON_ACCENT = 0x141418

SUBTITLES = {
    "writer": "Sélectionnez un passage ou\nplacez le curseur.",
    "calc": "Sélectionnez une cellule ou une plage.",
    "impress": "Structurez vos diapositives.",
}

BUTTONS = {
    "writer": (
        ("docs.write", "Rédiger avec l’IA", True),
        ("docs.rewrite", "Reformuler la sélection", False),
        ("docs.summarize", "Résumer le texte", False),
        ("docs.proofread", "Corriger l’orthographe", False),
        ("docs.structure", "Structurer en sections", False),
    ),
    "calc": (
        ("sheets.formula", "Générer une formule", True),
        ("sheets.explain", "Expliquer la sélection", False),
        ("sheets.analyze", "Analyser les données", False),
    ),
    "impress": (
        ("slides.outline", "Générer un plan", True),
        ("slides.build", "Créer des diapositives", False),
    ),
}


def buttons_for(kind: str) -> tuple[tuple[str, str, bool], ...]:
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


class AgenticToolPanel(unohelper.Base, XToolPanel, XSidebarPanel):
    def __init__(self, window: Any, min_height: int) -> None:
        self.Window = window
        self._min_height = min_height

    def createAccessible(self, parent: Any) -> Any:  # noqa: N802
        return self.Window

    def getHeightForWidth(self, width: int) -> Any:  # noqa: N802
        from com.sun.star.ui import LayoutSize  # type: ignore

        size = LayoutSize()
        size.Minimum = self._min_height
        size.Maximum = 2000
        size.Preferred = 1200
        return size

    def getMinimalWidth(self) -> int:  # noqa: N802
        return 260

    def getWindow(self) -> Any:  # noqa: N802
        return self.Window


class AgenticUIElement(unohelper.Base, XUIElement, XComponent):
    def __init__(self, ctx: Any, frame: Any, parent: Any, url: str) -> None:
        self.ctx = ctx
        self.Frame = frame
        self.ResourceURL = url
        self.Type = TOOLPANEL
        self._parent = parent
        self._window = None
        self._panel = None
        self._listeners: list[Any] = []

    def getFrame(self) -> Any:  # noqa: N802
        return self.Frame

    def getResourceURL(self) -> str:  # noqa: N802
        return self.ResourceURL

    def getType(self) -> int:  # noqa: N802
        return int(TOOLPANEL)

    def getRealInterface(self) -> Any:  # noqa: N802
        if self._panel is None:
            window, min_h = _build_window(self.ctx, self._parent, self.Frame)
            self._window = window
            self._panel = AgenticToolPanel(window, min_h)
        return self._panel

    def dispose(self) -> None:
        for listener in list(self._listeners):
            try:
                listener.disposing(self)
            except Exception:
                pass
        self._listeners.clear()
        window = self._window
        self._window = None
        self._panel = None
        if window is not None:
            try:
                window.dispose()
            except Exception:
                pass

    def addEventListener(self, listener: Any) -> None:  # noqa: N802
        if listener not in self._listeners:
            self._listeners.append(listener)

    def removeEventListener(self, listener: Any) -> None:  # noqa: N802
        if listener in self._listeners:
            self._listeners.remove(listener)


def _set_prop(obj: Any, name: str, value: Any) -> None:
    try:
        obj.setPropertyValue(name, value)
    except Exception:
        pass


def _add_control(
    smgr: Any,
    ctx: Any,
    container: Any,
    name: str,
    ctrl_service: str,
    model_service: str,
    props: dict[str, Any],
    rect: tuple[int, int, int, int],
) -> Any:
    from com.sun.star.awt.PosSize import POSSIZE  # type: ignore

    ctrl = smgr.createInstanceWithContext(ctrl_service, ctx)
    model = smgr.createInstanceWithContext(model_service, ctx)
    for k, v in props.items():
        _set_prop(model, k, v)
    ctrl.setModel(model)
    container.addControl(name, ctrl)
    x, y, w, h = rect
    ctrl.setPosSize(x, y, w, h, POSSIZE)
    ctrl.setVisible(True)
    return ctrl


class _ResizeFill(unohelper.Base, XWindowListener):
    def __init__(self, container: Any, controls: list[tuple[Any, int, int, int]]) -> None:
        self._container = container
        self._controls = controls

    def windowResized(self, event: Any) -> None:  # noqa: N802
        from com.sun.star.awt.PosSize import POSSIZE  # type: ignore

        pad_x = 14
        w = max(180, int(event.Width) - pad_x * 2)
        for ctrl, y, h, _ in self._controls:
            try:
                ctrl.setPosSize(pad_x, y, w, h, POSSIZE)
            except Exception:
                pass

    def windowMoved(self, event: Any) -> None:  # noqa: N802
        from .runtime import flush_pending_main

        flush_pending_main()

    def windowShown(self, event: Any) -> None:  # noqa: N802
        from .runtime import flush_pending_main

        flush_pending_main()

    def focusGained(self, event: Any) -> None:  # noqa: N802
        from .runtime import flush_pending_main

        flush_pending_main()

    def windowHidden(self, event: Any) -> None:  # noqa: N802
        return

    def disposing(self, event: Any) -> None:
        return


def _build_window(ctx: Any, parent: Any, frame: Any) -> tuple[Any, int]:
    from com.sun.star.awt.PosSize import POSSIZE  # type: ignore

    kind = _document_kind(frame)
    subtitle = SUBTITLES.get(kind, SUBTITLES["writer"])
    actions = buttons_for(kind)

    pad_x = 14
    btn_w = 232
    btn_h = 34
    gap = 8

    y_sub = 12
    # Docs : sous-titre sur deux lignes. Sheets et Slides : une ligne, boutons remontés de 16 px.
    y_actions = 56 if kind == "writer" else 40
    # Docs : sous-titre sur deux lignes (38). Sheets et Slides : une ligne (22), sinon le sous-titre
    # descend jusqu'à 50 et rogne le haut du bouton principal qui commence à 40.
    h_sub = 38 if kind == "writer" else 22
    # Séparateur de 1 px, 12 px sous le dernier bouton et 12 px au-dessus de « Réglages Agentic ».
    y_sep = y_actions + len(actions) * (btn_h + gap) - gap + 12
    y_settings = y_sep + 1 + 12
    y_status = y_settings + btn_h + 8
    min_h = y_status + 22 + 12

    smgr = ctx.ServiceManager
    container = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlContainer", ctx)
    cmodel = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlContainerModel", ctx)
    _set_prop(cmodel, "BackgroundColor", COLOR_PANEL_BG)
    container.setModel(cmodel)

    toolkit = smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
    container.createPeer(toolkit, parent)
    container.setPosSize(0, 0, pad_x * 2 + btn_w, 1200, POSSIZE)

    tracked: list[tuple[Any, int, int, int]] = []

    c_sub = _add_control(
        smgr, ctx, container, "subtitle",
        "com.sun.star.awt.UnoControlFixedText",
        "com.sun.star.awt.UnoControlFixedTextModel",
        {"Label": subtitle, "MultiLine": True, "TextColor": COLOR_MUTED, "BackgroundColor": COLOR_PANEL_BG, "FontHeight": 9.0, "Border": 0},
        (pad_x, y_sub, btn_w, h_sub),
    )
    tracked.append((c_sub, y_sub, h_sub, 0))

    for idx, (command, label, is_primary) in enumerate(actions):
        y = y_actions + idx * (btn_h + gap)
        props: dict[str, Any] = {
            "Label": label,
            "FocusOnClick": False,
            "PushButtonType": 0,
        }
        if is_primary:
            # Bouton principal Braise : fond d'accent, texte sombre gras, sans bordure dessinée.
            props["BackgroundColor"] = COLOR_ACCENT
            props["TextColor"] = COLOR_ON_ACCENT
            props["FontWeight"] = 150.0
        # Boutons secondaires : rendu GTK natif Agentic-Braise (ni fond ni couleur de texte forcés).
        ctrl = _add_control(
            smgr, ctx, container, command.replace(".", "_"),
            "com.sun.star.awt.UnoControlButton",
            "com.sun.star.awt.UnoControlButtonModel",
            props,
            (pad_x, y, btn_w, btn_h),
        )
        tracked.append((ctrl, y, btn_h, 0))
        ctrl.setVisible(True)

    c_sep = _add_control(
        smgr, ctx, container, "sep",
        "com.sun.star.awt.UnoControlFixedText",
        "com.sun.star.awt.UnoControlFixedTextModel",
        {"Label": "", "BackgroundColor": COLOR_BORDER, "Border": 0},
        (pad_x, y_sep, btn_w, 1),
    )
    tracked.append((c_sep, y_sep, 1, 0))

    ctrl_cfg = _add_control(
        smgr, ctx, container, "settings",
        "com.sun.star.awt.UnoControlButton",
        "com.sun.star.awt.UnoControlButtonModel",
        {
            "Label": "Réglages Agentic",
            "FocusOnClick": False,
        },
        (pad_x, y_settings, btn_w, btn_h),
    )
    tracked.append((ctrl_cfg, y_settings, btn_h, 0))

    c_status = _add_control(
        smgr, ctx, container, "status",
        "com.sun.star.awt.UnoControlFixedText",
        "com.sun.star.awt.UnoControlFixedTextModel",
        {"Label": "", "MultiLine": True, "TextColor": COLOR_MUTED, "BackgroundColor": COLOR_PANEL_BG, "FontHeight": 9.0, "Border": 0},
        (pad_x, y_status, btn_w, 22),
    )
    tracked.append((c_status, y_status, 22, 0))

    action_ctrls: list[Any] = []
    primary_ctrl = None
    for command, _label, is_primary in actions:
        ctrl = container.getControl(command.replace(".", "_"))
        if ctrl is None:
            continue
        action_ctrls.append(ctrl)
        if is_primary:
            primary_ctrl = ctrl
    action_ctrls.append(ctrl_cfg)

    def _set_status(text: str) -> None:
        busy = bool(text)
        style = busy_controls(busy)
        try:
            c_status.getModel().setPropertyValue("Label", text)
        except Exception:
            pass
        for ctrl in action_ctrls:
            try:
                ctrl.setEnable(bool(style["enabled"]))
            except Exception:
                pass
        if primary_ctrl is not None:
            try:
                model = primary_ctrl.getModel()
                model.setPropertyValue("BackgroundColor", int(style["primary_bg"]))
                model.setPropertyValue("TextColor", int(style["primary_fg"]))
            except Exception:
                pass

    for command, _label, _primary in actions:
        ctrl = container.getControl(command.replace(".", "_"))
        if ctrl is not None:
            ctrl.addActionListener(_Click(ctx, command, _set_status))
    ctrl_cfg.addActionListener(_Click(ctx, "settings", _set_status))

    container.addWindowListener(_ResizeFill(container, tracked))
    container.setVisible(True)
    return container, min_h


class _Click(unohelper.Base, XActionListener):
    def __init__(self, ctx: Any, command: str, on_status: Any) -> None:
        self.ctx = ctx
        self.command = command
        self.on_status = on_status

    def disposing(self, event: Any) -> None:
        return

    def actionPerformed(self, event: Any) -> None:  # noqa: N802
        from .runtime import run_command

        run_command(self.ctx, self.command, on_status=self.on_status)
