# Exécution des commandes dans LibreOffice. GNU GPL v3.
"""Relie le document courant, le pont agenticd et les dialogues."""

from __future__ import annotations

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

_BUSY = threading.Lock()


class _Prefetched:
    def __init__(self, text: str) -> None:
        self.text = text

    def complete(self, prompt: str, system: str = "") -> str:
        return self.text


def _invoke_main(ctx: Any, fn: Callable[[], None]) -> None:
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
        return
    except Exception:
        pass
    try:
        import uno  # type: ignore

        uno.invoke(fn, ())
        return
    except Exception:
        fn()


def _execute(ctx: Any, name: str, completer: Any | None, prompt: str) -> Any:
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
    doc = wrap_document(current_document(ctx))
    job: dict[str, Any] = {"name": name, "prompt": prompt, "doc": doc}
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


def run_command(
    ctx: Any,
    name: str,
    completer: Any | None = None,
    on_status: Callable[[str], None] | None = None,
) -> Any:
    try:
        if name == "panel":
            show_message(
                ctx,
                "Agentic IA",
                "Utilisez le menu Agentic IA, la barre d'outils ou le panneau latéral.",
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

        if not _BUSY.acquire(blocking=False):
            if on_status:
                on_status("Une action Agentic IA est déjà en cours.")
            return None
        job = _snapshot(ctx, name, prompt)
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
                    else:
                        _execute(ctx, name, _Prefetched(text), prompt)
                    if on_status:
                        on_status("")
                finally:
                    _BUSY.release()

            _invoke_main(ctx, finish)

        threading.Thread(target=worker, name="agentic-office-ia", daemon=True).start()
        return None
    except Exception as exc:
        show_error(ctx, exc if isinstance(exc, OfficeError) else OfficeError(str(exc)))
        return None
