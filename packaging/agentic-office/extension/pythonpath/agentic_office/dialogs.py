# Boîtes de dialogue UNO en français. GNU GPL v3.
"""Saisie, messages et ouverture des réglages Agentic Chat."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from .errors import OfficeError


def _toolkit(ctx: Any) -> Any:
    return ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.awt.Toolkit", ctx
    )


def show_error(ctx: Any, error: Exception) -> None:
    message = error.message if isinstance(error, OfficeError) else str(error)
    show_message(ctx, "Agentic IA", message)
    if isinstance(error, OfficeError) and error.code in {
        "daemon",
        "cle_absente",
        "auth",
        "reseau",
    }:
        if ask_yes_no(ctx, "Ouvrir les réglages d’Agentic Chat ?"):
            open_chat_settings()


def show_message(ctx: Any, title: str, message: str) -> None:
    try:
        toolkit = _toolkit(ctx)
        parent = toolkit.getDesktopWindow()
        box = toolkit.createMessageBox(
            parent,
            _message_box_type("INFOBOX"),
            1,
            title,
            message,
        )
        box.execute()
    except Exception:
        print(f"{title}: {message}")


def ask_yes_no(ctx: Any, message: str) -> bool:
    try:
        toolkit = _toolkit(ctx)
        parent = toolkit.getDesktopWindow()
        box = toolkit.createMessageBox(
            parent,
            _message_box_type("QUERYBOX"),
            3,
            "Agentic IA",
            message,
        )
        return int(box.execute()) == 2
    except Exception:
        return False


def ask_text(ctx: Any, title: str, prompt: str) -> str:
    """Demande une consigne. Repli stdin si l’interface UNO est absente."""
    try:
        return _uno_input(ctx, title, prompt)
    except Exception:
        try:
            return input(f"{prompt} ").strip()
        except EOFError:
            return ""


def open_chat_settings() -> None:
    binary = shutil.which("agentic-chat")
    if not binary:
        return
    subprocess.Popen(  # noqa: S603
        [binary],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _message_box_type(name: str) -> Any:
    from com.sun.star.awt.MessageBoxType import INFOBOX, QUERYBOX  # type: ignore

    return QUERYBOX if name == "QUERYBOX" else INFOBOX


def _uno_input(ctx: Any, title: str, prompt: str) -> str:
    import uno  # type: ignore
    from com.sun.star.awt.PosSize import HEIGHT, POSSIZE, WIDTH, X, Y  # type: ignore

    smgr = ctx.ServiceManager
    dialog = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", ctx)
    model = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", ctx)
    dialog.setModel(model)
    model.setPropertyValue("Title", title)
    model.setPropertyValue("Width", 220)
    model.setPropertyValue("Height", 80)

    label = model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
    label.setPropertyValue("Name", "label")
    label.setPropertyValue("Label", prompt)
    model.insertByName("label", label)

    edit = model.createInstance("com.sun.star.awt.UnoControlEditModel")
    edit.setPropertyValue("Name", "edit")
    model.insertByName("edit", edit)

    ok = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    ok.setPropertyValue("Name", "ok")
    ok.setPropertyValue("Label", "Insérer")
    ok.setPropertyValue("PushButtonType", 1)
    model.insertByName("ok", ok)

    cancel = model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    cancel.setPropertyValue("Name", "cancel")
    cancel.setPropertyValue("Label", "Annuler")
    cancel.setPropertyValue("PushButtonType", 2)
    model.insertByName("cancel", cancel)

    dialog.setVisible(False)
    toolkit = _toolkit(ctx)
    dialog.createPeer(toolkit, None)
    dialog.getControl("label").setPosSize(8, 8, 204, 12, POSSIZE)
    dialog.getControl("edit").setPosSize(8, 24, 204, 14, POSSIZE)
    dialog.getControl("ok").setPosSize(80, 50, 60, 16, POSSIZE)
    dialog.getControl("cancel").setPosSize(148, 50, 60, 16, POSSIZE)
    dialog.setPosSize(0, 0, 220, 80, POSSIZE)
    result = dialog.execute()
    text = ""
    if result == 1:
        text = str(dialog.getControl("edit").getText() or "")
    dialog.dispose()
    _ = uno
    _ = (HEIGHT, WIDTH, X, Y)
    return text.strip()
