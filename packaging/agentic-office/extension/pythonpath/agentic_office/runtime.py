# Exécution des commandes dans LibreOffice. GNU GPL v3.
"""Relie le document courant, le pont agenticd et les dialogues."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from typing import Any, Callable

from . import commands
from .bridge import DaemonBridge
from .dialogs import ask_text, show_error, show_message
from .errors import OfficeError
from .uno_ops import current_document, wrap_document

PROMPTED = {
    "docs.write": "Consigne de rédaction",
    "sheets.formula": "Décrivez la formule souhaitée",
    "slides.outline": "Sujet de la présentation",
    "slides.build": "Consigne pour les diapositives",
}

CHANGED_MSG = (
    "Le document ou la sélection a changé pendant la génération. Relancez la commande."
)

_BUSY = threading.Lock()
_BUSY_GUARD = threading.Lock()
_BUSY_TOKEN = 0
_PENDING_MAIN: list[Callable[[], None]] = []


def _acquire_busy() -> int | None:
    global _BUSY_TOKEN
    with _BUSY_GUARD:
        if not _BUSY.acquire(blocking=False):
            return None
        _BUSY_TOKEN += 1
        return _BUSY_TOKEN


def _release_busy(token: int | None) -> None:
    if token is None:
        return
    with _BUSY_GUARD:
        if token == _BUSY_TOKEN and _BUSY.locked():
            _BUSY.release()


class _Prefetched:
    def __init__(self, text: str) -> None:
        self.text = text

    def complete(self, prompt: str, system: str = "") -> str:
        return self.text


def _invoke_main(ctx: Any, fn: Callable[[], None]) -> bool:
    """Réinjecte un appel sur le fil principal UNO (AsyncCallback)."""
    try:
        import unohelper  # type: ignore
        from com.sun.star.awt import XCallback  # type: ignore

        class _Cb(unohelper.Base, XCallback):
            def notify(self, _data: Any) -> None:  # noqa: N802
                fn()

        callback = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.awt.AsyncCallback", ctx
        )
        callback.addCallback(_Cb(), None)
        return True
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"agentic-office: AsyncCallback indisponible ({exc})\n")
        return False


def _document_token(raw: Any) -> tuple[Any, ...]:
    url = ""
    uid = ""
    try:
        url = str(raw.getURL() or "")
    except Exception:
        url = ""
    try:
        uid = str(raw.getRuntimeUID() or "")
    except Exception:
        uid = ""
    return (id(raw), url, uid)


def _same_document(left: Any, right: Any) -> bool:
    if left is right:
        return True
    left_token = _document_token(left)
    right_token = _document_token(right)
    if left_token[2] and left_token[2] == right_token[2]:
        return True
    if left_token[1] and left_token[1] == right_token[1]:
        return True
    return False


def _writer_range_fingerprint(doc: Any) -> tuple[Any, ...]:
    raw = getattr(doc, "doc", None)
    if raw is None:
        text = str(doc.selected_text() or "")
        selection = str(getattr(doc, "selection", "") or "")
        start = str(getattr(doc, "text", "") or "").find(selection) if selection else -1
        return ("docs", text, selection, start)
    try:
        controller = raw.getCurrentController()
        selection = controller.getSelection()
        if selection is None or selection.getCount() < 1:
            cursor = controller.getViewCursor()
            text = raw.getText()
            probe = text.createTextCursor()
            probe.gotoStart(False)
            probe.gotoRange(cursor.getStart(), True)
            offset = len(probe.getString() or "")
            return ("docs", "", offset, offset)
        rng = selection.getByIndex(0)
        # compareRegionStarts/Ends ne renvoie que -1, 0 ou 1 : deux plages
        # au même texte restent distinctes seulement si on compare la plage
        # d'origine, conservée par createTextCursorByRange.
        text = rng.getText()
        origin = text.createTextCursorByRange(rng)
        return ("docs", str(rng.getString() or ""), id(text), origin)
    except Exception:
        return ("docs", str(doc.selected_text() or ""))


def _selection_fingerprint(doc: Any, name: str) -> tuple[Any, ...]:
    if name.startswith("docs."):
        try:
            return _writer_range_fingerprint(doc)
        except Exception:
            return ("docs", "")
    if name.startswith("sheets."):
        values = getattr(doc, "range_values", None) or []
        frozen = tuple(tuple(str(cell) for cell in row) for row in values)
        sheet = str(getattr(doc, "sheet_name", "") or "")
        if not sheet:
            raw = getattr(doc, "doc", None)
            try:
                sheet = str(raw.getCurrentController().getActiveSheet().getName() or "")
            except Exception:
                sheet = ""
        return (
            "sheets",
            sheet,
            str(getattr(doc, "selection", "") or ""),
            str(getattr(doc, "selected_formula", "") or ""),
            frozen,
        )
    if name.startswith("slides."):
        slides = getattr(doc, "slides", None) or []
        return ("slides", len(slides), str(getattr(doc, "selection", "") or ""))
    return (name,)


def _execute(ctx: Any, name: str, completer: Any | None, prompt: str, doc: Any | None = None) -> Any:
    if doc is None:
        doc = wrap_document(current_document(ctx))
    bridge = completer or DaemonBridge()
    if name == "docs.write":
        return commands.docs_write(doc, bridge, prompt)
    if name == "docs.rewrite":
        return commands.docs_rewrite(doc, bridge)
    if name == "docs.summarize":
        return commands.docs_summarize(doc, bridge)
    if name == "docs.proofread":
        return commands.docs_proofread(doc, bridge)
    if name == "docs.structure":
        return commands.docs_structure(doc, bridge)
    if name == "sheets.formula":
        return commands.sheets_formula(doc, bridge, prompt)
    if name == "sheets.explain":
        result = commands.sheets_explain(doc, bridge)
        show_message(ctx, "Formule expliquée", str(result))
        return result
    if name == "sheets.analyze":
        return commands.sheets_analyze(doc, bridge)
    if name == "slides.outline":
        return commands.slides_outline(doc, bridge, prompt)
    if name == "slides.build":
        return commands.slides_build(doc, bridge, prompt)
    raise OfficeError(f"Commande inconnue : {name}.", code="commande")


def _snapshot(ctx: Any, name: str, prompt: str) -> dict[str, Any]:
    raw = current_document(ctx)
    doc = wrap_document(raw)
    job: dict[str, Any] = {
        "name": name,
        "prompt": prompt,
        "doc": doc,
        "raw_doc": raw,
        "fingerprint": _selection_fingerprint(doc, name),
    }
    if name == "docs.write":
        job["source"] = commands._require(prompt)
        job["system_key"] = "DOCS_WRITE"
    elif name == "docs.rewrite":
        source = doc.selected_text().strip()
        if not source:
            raise commands.empty_selection("un passage de texte")
        job["source"] = source
        job["system_key"] = "DOCS_REWRITE"
    elif name == "docs.summarize":
        source = doc.selected_text().strip()
        if not source:
            raise commands.empty_selection("le texte à résumer")
        job["source"] = source
        job["system_key"] = "DOCS_SUMMARIZE"
    elif name == "docs.proofread":
        source = doc.selected_text().strip()
        if not source:
            raise commands.empty_selection("le texte à corriger")
        job["source"] = source
        job["system_key"] = "DOCS_PROOFREAD"
    elif name == "docs.structure":
        source = doc.selected_text().strip()
        if not source:
            raise commands.empty_selection("le texte à structurer")
        job["source"] = source
        job["system_key"] = "DOCS_STRUCTURE"
    elif name == "sheets.formula":
        job["source"] = commands._require(prompt)
        job["system_key"] = "SHEETS_FORMULA"
    elif name == "sheets.explain":
        formula = (doc.selected_formula or doc.cells.get(doc.selection, "")).strip()
        if not formula:
            raise commands.empty_selection("une formule")
        job["source"] = formula
        job["system_key"] = "SHEETS_EXPLAIN"
    elif name == "sheets.analyze":
        if not doc.range_values:
            raise commands.empty_selection("une plage de cellules")
        job["source"] = "\n".join("\t".join(row) for row in doc.range_values)
        job["system_key"] = "SHEETS_ANALYZE"
    elif name == "slides.outline":
        job["source"] = commands._require(prompt)
        job["system_key"] = "SLIDES_OUTLINE"
    elif name == "slides.build":
        job["source"] = commands._require(prompt)
        job["system_key"] = "SLIDES_BUILD"
    else:
        raise OfficeError(f"Commande inconnue : {name}.", code="commande")
    return job


def _complete_job(job: dict[str, Any], completer: Any) -> str:
    from . import prompts

    system = getattr(prompts, str(job["system_key"]))
    return completer.complete(str(job["source"]), system)


def _writer_range_unchanged(raw: Any, fingerprint: tuple[Any, ...]) -> bool:
    if len(fingerprint) < 4 or fingerprint[0] != "docs":
        return False
    origin = fingerprint[3]
    expected = str(fingerprint[1] or "")
    try:
        controller = raw.getCurrentController()
        selection = controller.getSelection()
        if selection is None or selection.getCount() < 1:
            current = controller.getViewCursor()
        else:
            current = selection.getByIndex(0)
        text = current.getText()
        if text != origin.getText():
            return False
        if int(text.compareRegionStarts(origin, current)) != 0:
            return False
        if int(text.compareRegionEnds(origin, current)) != 0:
            return False
        return str(current.getString() or "") == expected
    except Exception:
        return False


def _target_still_valid(ctx: Any, job: dict[str, Any]) -> bool:
    try:
        current = current_document(ctx)
    except Exception:
        return False
    raw = job.get("raw_doc")
    if raw is None or not _same_document(current, raw):
        return False
    try:
        fingerprint = job.get("fingerprint")
        if (
            str(job.get("name") or "").startswith("docs.")
            and isinstance(fingerprint, tuple)
            and len(fingerprint) >= 4
            and hasattr(fingerprint[3], "getText")
        ):
            return _writer_range_unchanged(current, fingerprint)
        wrapped = wrap_document(current)
        return _selection_fingerprint(wrapped, str(job["name"])) == fingerprint
    except Exception:
        return False


def _notify_failure(message: str) -> bool:
    sender = shutil.which("notify-send") or "/usr/bin/notify-send"
    try:
        proc = subprocess.run(  # noqa: S603
            [sender, "Agentic IA", message],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        print(f"Agentic IA: {message}", file=sys.stderr)
        return False


def flush_pending_main() -> None:
    pending = list(_PENDING_MAIN)
    _PENDING_MAIN.clear()
    for callback in pending:
        callback()


def _clear_status(on_status: Callable[[str], None] | None) -> None:
    if on_status:
        on_status("")


def run_command(
    ctx: Any,
    name: str,
    completer: Any | None = None,
    on_status: Callable[[str], None] | None = None,
) -> Any:
    held = False
    try:
        flush_pending_main()
        if name == "panel":
            show_message(
                ctx,
                "Agentic IA",
                "Utilisez le menu Agentic IA, la barre d’outils ou le panneau latéral.",
            )
            return None
        if name == "settings":
            from .dialogs import open_chat_settings

            open_chat_settings()
            return None
        prompt = ""
        if name in PROMPTED:
            prompt = ask_text(ctx, "Agentic IA", PROMPTED[name])
            if not prompt:
                _clear_status(on_status)
                return None
        sync = completer is not None
        if not sync:
            try:
                import uno  # type: ignore

                uno.getComponentContext()
            except Exception:
                sync = True
        if sync:
            return _execute(ctx, name, completer, prompt)

        job = _snapshot(ctx, name, prompt)
        busy_token = _acquire_busy()
        if busy_token is None:
            show_error(ctx, OfficeError("Une action Agentic IA est déjà en cours."))
            return None
        held = True
        if on_status:
            on_status("Génération en cours…")
        bridge = DaemonBridge()

        def worker() -> None:
            error: Exception | None = None
            text = ""
            try:
                text = _complete_job(job, bridge)
            except Exception as exc:  # noqa: BLE001
                error = exc

            def finish() -> None:
                try:
                    if error is not None:
                        show_error(
                            ctx,
                            error if isinstance(error, OfficeError) else OfficeError(str(error)),
                        )
                    elif not _target_still_valid(ctx, job):
                        show_error(ctx, OfficeError(CHANGED_MSG, code="selection"))
                    else:
                        _execute(ctx, name, _Prefetched(text), prompt, doc=job["doc"])
                except Exception as exc:  # noqa: BLE001
                    show_error(ctx, exc if isinstance(exc, OfficeError) else OfficeError(str(exc)))
                finally:
                    _clear_status(on_status)
                    _release_busy(busy_token)

            if not _invoke_main(ctx, finish):
                def report_failure() -> None:
                    try:
                        show_error(
                            ctx,
                            OfficeError(
                                "Le résultat n’a pas pu être appliqué dans LibreOffice. Relancez la commande."
                            ),
                        )
                    finally:
                        _clear_status(on_status)
                        _release_busy(busy_token)

                if not _invoke_main(ctx, report_failure):
                    # Les deux AsyncCallback ont échoué. Le fil de travail
                    # n'ouvre pas de dialogue UNO et ne touche pas aux contrôles.
                    message = (
                        "Le résultat n’a pas pu être appliqué dans LibreOffice. "
                        "Relancez la commande."
                    )
                    notified = _notify_failure(message)

                    def restore() -> None:
                        try:
                            if not notified:
                                show_error(ctx, OfficeError(message))
                        finally:
                            _clear_status(on_status)

                    # Le verrou est rendu tout de suite. Les contrôles UNO
                    # ne sont rétablis que sur le fil principal.
                    _release_busy(busy_token)
                    _PENDING_MAIN.append(restore)
                    if not notified:
                        def retry_restore() -> None:
                            import time

                            for _ in range(25):
                                if _invoke_main(ctx, flush_pending_main):
                                    return
                                time.sleep(0.2)

                        threading.Thread(
                            target=retry_restore,
                            name="agentic-office-restore",
                            daemon=True,
                        ).start()

        threading.Thread(target=worker, name="agentic-office-ia", daemon=True).start()
        held = False
        return None
    except Exception as exc:
        show_error(ctx, exc if isinstance(exc, OfficeError) else OfficeError(str(exc)))
        _clear_status(on_status)
        return None
    finally:
        if held:
            _release_busy(busy_token if "busy_token" in locals() else None)
            _clear_status(on_status)
