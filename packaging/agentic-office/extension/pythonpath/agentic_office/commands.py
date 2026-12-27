# Commandes Docs, Sheets et Slides. GNU GPL v3.
"""Orchestration IA + insertion, annulable en un seul Ctrl+Z."""

from __future__ import annotations

from typing import Any

from . import prompts
from .bridge import Completer
from .document import CalcDoc, ImpressDoc, WriterDoc
from .errors import OfficeError, empty_prompt, empty_selection
from .parse import extract_formula, extract_json


def _require(text: str) -> str:
    value = (text or "").strip()
    if not value:
        raise empty_prompt()
    return value


def _undo(doc: Any, title: str):
    undo = getattr(doc, "undo", None)
    if undo is None:
        return _NullUndo()
    undo.enter(title)
    return undo


class _NullUndo:
    def leave(self) -> None:
        return


def docs_write(doc: WriterDoc, completer: Completer, prompt: str) -> str:
    text = completer.complete(_require(prompt), prompts.DOCS_WRITE)
    undo = _undo(doc, "Agentic IA : rédiger")
    try:
        doc.append_text(text)
    finally:
        undo.leave()
    return text


def docs_rewrite(doc: WriterDoc, completer: Completer) -> str:
    source = doc.selected_text().strip()
    if not source:
        raise empty_selection("un passage de texte")
    text = completer.complete(source, prompts.DOCS_REWRITE)
    undo = _undo(doc, "Agentic IA : reformuler")
    try:
        doc.replace_selection(text)
    finally:
        undo.leave()
    return text


def docs_summarize(doc: WriterDoc, completer: Completer) -> str:
    source = doc.selected_text().strip()
    if not source:
        raise empty_selection("le texte à résumer")
    text = completer.complete(source, prompts.DOCS_SUMMARIZE)
    undo = _undo(doc, "Agentic IA : résumer")
    try:
        doc.append_text(text)
    finally:
        undo.leave()
    return text


def docs_proofread(doc: WriterDoc, completer: Completer) -> str:
    source = doc.selected_text().strip()
    if not source:
        raise empty_selection("le texte à corriger")
    text = completer.complete(source, prompts.DOCS_PROOFREAD)
    undo = _undo(doc, "Agentic IA : corriger")
    try:
        doc.replace_selection(text)
    finally:
        undo.leave()
    return text


def docs_structure(doc: WriterDoc, completer: Completer) -> list[dict[str, Any]]:
    source = doc.selected_text().strip()
    if not source:
        raise empty_selection("le texte à structurer")
    raw = completer.complete(source, prompts.DOCS_STRUCTURE)
    data = extract_json(raw)
    blocks = data.get("blocks") if isinstance(data, dict) else data
    if not isinstance(blocks, list) or not blocks:
        raise OfficeError("La structure proposée est vide.", code="reponse")
    undo = _undo(doc, "Agentic IA : structurer")
    try:
        doc.apply_blocks(blocks)
    finally:
        undo.leave()
    return blocks


def sheets_formula(doc: CalcDoc, completer: Completer, prompt: str) -> str:
    raw = completer.complete(_require(prompt), prompts.SHEETS_FORMULA)
    formula = extract_formula(raw)
    undo = _undo(doc, "Agentic IA : formule")
    try:
        doc.write_cell(doc.selection or "A1", formula)
    finally:
        undo.leave()
    return formula


def sheets_explain(doc: CalcDoc, completer: Completer) -> str:
    formula = (doc.selected_formula or doc.cells.get(doc.selection, "")).strip()
    if not formula:
        raise empty_selection("une formule")
    return completer.complete(formula, prompts.SHEETS_EXPLAIN)


def sheets_analyze(doc: CalcDoc, completer: Completer) -> dict[str, Any]:
    if not doc.range_values:
        raise empty_selection("une plage de cellules")
    lines = ["\t".join(row) for row in doc.range_values]
    raw = completer.complete("\n".join(lines), prompts.SHEETS_ANALYZE)
    data = extract_json(raw)
    if not isinstance(data, dict):
        raise OfficeError("L'analyse de plage est illisible.", code="reponse")
    rows = data.get("rows") or []
    summary = str(data.get("summary") or "")
    undo = _undo(doc, "Agentic IA : analyser la plage")
    try:
        table = [[summary or "Analyse"]]
        if isinstance(rows, list):
            table.extend([[str(c) for c in row] for row in rows if isinstance(row, list)])
        origin = doc.selection or "A1"
        doc.write_table(origin, table)
    finally:
        undo.leave()
    return data


def slides_outline(doc: ImpressDoc, completer: Completer, prompt: str) -> dict[str, Any]:
    raw = completer.complete(_require(prompt), prompts.SLIDES_OUTLINE)
    data = extract_json(raw)
    if not isinstance(data, dict):
        raise OfficeError("Le plan de présentation est illisible.", code="reponse")
    slides = data.get("slides") or []
    if not isinstance(slides, list) or not slides:
        raise OfficeError("Le plan ne contient aucune diapositive.", code="reponse")
    undo = _undo(doc, "Agentic IA : plan de présentation")
    try:
        doc.add_slides(slides)
    finally:
        undo.leave()
    return data


def slides_build(doc: ImpressDoc, completer: Completer, prompt: str) -> list[dict[str, Any]]:
    raw = completer.complete(_require(prompt), prompts.SLIDES_BUILD)
    data = extract_json(raw)
    slides = data.get("slides") if isinstance(data, dict) else data
    if not isinstance(slides, list) or not slides:
        raise OfficeError("Aucune diapositive n'a été produite.", code="reponse")
    undo = _undo(doc, "Agentic IA : diapositives")
    try:
        doc.add_slides(slides)
    finally:
        undo.leave()
    return slides


COMMANDS = {
    "docs.write": docs_write,
    "docs.rewrite": docs_rewrite,
    "docs.summarize": docs_summarize,
    "docs.proofread": docs_proofread,
    "docs.structure": docs_structure,
    "sheets.formula": sheets_formula,
    "sheets.explain": sheets_explain,
    "sheets.analyze": sheets_analyze,
    "slides.outline": slides_outline,
    "slides.build": slides_build,
}
