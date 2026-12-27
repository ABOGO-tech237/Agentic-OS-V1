#!/usr/bin/env python3
# Test LibreOffice headless d'Agentic Office. GNU GPL v3.
"""Ouvre Writer, Calc et Impress, insère via UNO, vérifie l'annulation."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OFFICE = REPO / "packaging/agentic-office/extension/pythonpath"
sys.path.insert(0, str(OFFICE))

from agentic_office.bridge import MockCompleter  # noqa: E402
from agentic_office.commands import docs_write, sheets_formula, slides_build  # noqa: E402
from agentic_office.uno_ops import UnoCalcDoc, UnoImpressDoc, UnoWriterDoc  # noqa: E402


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def connect(port: int, timeout: float = 40.0):
    import uno
    from com.sun.star.connection import NoConnectException  # type: ignore

    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local
    )
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            return resolver.resolve(
                f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
            )
        except NoConnectException as exc:
            last = exc
            time.sleep(0.4)
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.4)
    raise RuntimeError(f"LibreOffice UNO injoignable : {last}")


def main() -> int:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("LibreOffice absent : test headless ignoré")
        return 0
    try:
        import uno  # noqa: F401
    except ImportError:
        print("python3-uno absent : test headless ignoré")
        return 0

    tmp = tempfile.TemporaryDirectory()
    profile = Path(tmp.name) / "profile"
    profile.mkdir()
    port = free_port()
    env = os.environ.copy()
    env["SAL_USE_VCLPLUGIN"] = "svp"
    proc = subprocess.Popen(  # noqa: S603
        [
            soffice,
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--nologo",
            f"-env:UserInstallation=file://{profile}",
            f"--accept=socket,host=127.0.0.1,port={port};urp;StarOffice.ServiceManager",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    try:
        ctx = connect(port)
        desktop = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", ctx
        )
        writer = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, ())
        wdoc = UnoWriterDoc(writer)
        docs_write(wdoc, MockCompleter(default="Phrase Agentic Docs."), "Rédige")
        text = writer.getText().getString()
        if "Phrase Agentic Docs." not in text:
            raise SystemExit(f"insertion Writer absente : {text!r}")
        writer.getUndoManager().undo()
        undone = writer.getText().getString()
        if "Phrase Agentic Docs." in undone:
            raise SystemExit("Ctrl+Z Writer n'a pas annulé l'insertion")
        writer.close(True)

        calc = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, ())
        cdoc = UnoCalcDoc(calc)
        cdoc.selection = "A1"
        sheets_formula(
            cdoc,
            MockCompleter(default='{"formula":"=1+2","explanation":"somme"}'),
            "addition",
        )
        formula = calc.getSheets().getByIndex(0).getCellRangeByName("A1").getCellByPosition(0, 0).getFormula()
        if formula.replace(" ", "") not in {"=1+2", "=1+2.0"} and "1+2" not in formula:
            raise SystemExit(f"formule Calc inattendue : {formula!r}")
        calc.close(True)

        impress = desktop.loadComponentFromURL("private:factory/simpress", "_blank", 0, ())
        idoc = UnoImpressDoc(impress)
        before = impress.getDrawPages().getCount()
        slides_build(
            idoc,
            MockCompleter(
                default='{"slides":[{"title":"Titre","bullets":["Point"],"notes":"Note"}]}'
            ),
            "crée une diapo",
        )
        after = impress.getDrawPages().getCount()
        if after <= before:
            raise SystemExit("aucune diapositive Impress ajoutée")
        impress.close(True)
        print("lo-headless-office ok")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        tmp.cleanup()


if __name__ == "__main__":
    sys.exit(main())
