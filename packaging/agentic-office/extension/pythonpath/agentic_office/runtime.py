# Exécution des commandes dans LibreOffice. GNU GPL v3.
"""Relie le document courant, le pont agenticd et les dialogues."""

from __future__ import annotations

from typing import Any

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


def run_command(ctx: Any, name: str, completer: Any | None = None) -> Any:
    try:
        doc = wrap_document(current_document(ctx))
        bridge = completer or DaemonBridge()
        prompt = ""
        if name in PROMPTED:
            prompt = ask_text(ctx, "Agentic IA", PROMPTED[name])
            if not prompt:
                return None
        if name == "docs.write":
            result = commands.docs_write(doc, bridge, prompt)
        elif name == "docs.rewrite":
            result = commands.docs_rewrite(doc, bridge)
        elif name == "docs.summarize":
            result = commands.docs_summarize(doc, bridge)
        elif name == "docs.proofread":
            result = commands.docs_proofread(doc, bridge)
        elif name == "docs.structure":
            result = commands.docs_structure(doc, bridge)
        elif name == "sheets.formula":
            result = commands.sheets_formula(doc, bridge, prompt)
        elif name == "sheets.explain":
            result = commands.sheets_explain(doc, bridge)
            show_message(ctx, "Formule expliquée", str(result))
        elif name == "sheets.analyze":
            result = commands.sheets_analyze(doc, bridge)
        elif name == "slides.outline":
            result = commands.slides_outline(doc, bridge, prompt)
        elif name == "slides.build":
            result = commands.slides_build(doc, bridge, prompt)
        elif name == "panel":
            show_message(
                ctx,
                "Agentic IA",
                "Utilisez le menu Agentic IA, la barre d'outils ou le panneau latéral.",
            )
            return None
        elif name == "settings":
            from .dialogs import open_chat_settings

            open_chat_settings()
            return None
        else:
            raise OfficeError(f"Commande inconnue : {name}.", code="commande")
        return result
    except Exception as exc:
        show_error(ctx, exc if isinstance(exc, OfficeError) else OfficeError(str(exc)))
        return None
