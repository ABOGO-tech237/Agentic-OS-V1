# Opérations UNO sur Writer, Calc et Impress. GNU GPL v3.
"""Insertion native, regroupée dans un seul contexte d’annulation."""

from __future__ import annotations

from typing import Any

from .document import CalcDoc, ImpressDoc, WriterDoc
from .errors import OfficeError, empty_selection


class UnoUndo:
    def __init__(self, document: Any) -> None:
        self.document = document
        self.manager = None
        try:
            self.manager = document.getUndoManager()
        except Exception:
            self.manager = None

    def enter(self, title: str) -> None:
        if self.manager is not None:
            self.manager.enterUndoContext(title)

    def leave(self) -> None:
        if self.manager is not None:
            self.manager.leaveUndoContext()


def current_document(ctx: Any) -> Any:
    desktop = ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.frame.Desktop", ctx
    )
    doc = desktop.getCurrentComponent()
    if doc is None:
        raise OfficeError("Aucun document n’est ouvert.", code="document")
    return doc


def document_kind(doc: Any) -> str:
    if doc.supportsService("com.sun.star.text.TextDocument"):
        return "writer"
    if doc.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
        return "calc"
    if doc.supportsService("com.sun.star.presentation.PresentationDocument"):
        return "impress"
    raise OfficeError(
        "Agentic IA fonctionne dans Docs, Sheets et Slides.",
        code="document",
    )


class UnoWriterDoc(WriterDoc):
    def __init__(self, doc: Any) -> None:
        super().__init__()
        self.doc = doc
        self.undo = UnoUndo(doc)

    def selected_text(self) -> str:
        try:
            selection = self.doc.getCurrentController().getSelection()
            if selection is not None and selection.getCount() > 0:
                text = selection.getByIndex(0).getString()
                if text:
                    return str(text)
        except Exception:
            pass
        return str(self.doc.getText().getString() or "")

    def replace_selection(self, value: str) -> None:
        controller = self.doc.getCurrentController()
        selection = controller.getSelection()
        if selection is not None and selection.getCount() > 0:
            rng = selection.getByIndex(0)
            if rng.getString():
                rng.setString(value)
                return
        cursor = controller.getViewCursor()
        cursor.setString(value)

    def append_text(self, value: str) -> None:
        text = self.doc.getText()
        cursor = text.createTextCursor()
        cursor.gotoEnd(False)
        if text.getString():
            text.insertControlCharacter(cursor, 0, False)  # PARAGRAPH_BREAK = 0
        text.insertString(cursor, value, False)

    def apply_blocks(self, blocks: list[dict[str, Any]]) -> None:
        text = self.doc.getText()
        cursor = text.createTextCursor()
        cursor.gotoEnd(False)
        for block in blocks:
            kind = str(block.get("type") or "paragraph")
            if kind == "heading":
                level = int(block.get("level") or 1)
                style = f"Heading {max(1, min(level, 3))}"
                text.insertControlCharacter(cursor, 0, False)
                cursor.setPropertyValue("ParaStyleName", style)
                text.insertString(cursor, str(block.get("text") or ""), False)
            elif kind == "table":
                rows = block.get("rows") or []
                if not rows:
                    continue
                cols = max(len(row) for row in rows)
                table = self.doc.createInstance("com.sun.star.text.TextTable")
                table.initialize(len(rows), cols)
                text.insertTextContent(cursor, table, False)
                for r_index, row in enumerate(rows):
                    for c_index in range(cols):
                        cell_name = f"{chr(ord('A') + c_index)}{r_index + 1}"
                        value = row[c_index] if c_index < len(row) else ""
                        table.getCellByName(cell_name).setString(str(value))
            else:
                text.insertControlCharacter(cursor, 0, False)
                cursor.setPropertyValue("ParaStyleName", "Standard")
                text.insertString(cursor, str(block.get("text") or ""), False)


class UnoCalcDoc(CalcDoc):
    def __init__(self, doc: Any) -> None:
        super().__init__()
        self.doc = doc
        self.undo = UnoUndo(doc)
        self.sheet_name = ""
        self._sync()

    def _sheet(self) -> Any:
        return self.doc.getCurrentController().getActiveSheet()

    def _sync(self) -> None:
        try:
            self.sheet_name = str(self._sheet().getName() or "")
            selection = self.doc.getCurrentController().getSelection()
            addr = selection.getRangeAddress()
            self.selection = _col_row(addr.StartColumn, addr.StartRow)
            cell = self._sheet().getCellByPosition(addr.StartColumn, addr.StartRow)
            formula = str(cell.getFormula() or "")
            self.selected_formula = formula if formula.startswith("=") else ""
            rows: list[list[str]] = []
            for row in range(addr.StartRow, addr.EndRow + 1):
                line = []
                for col in range(addr.StartColumn, addr.EndColumn + 1):
                    item = self._sheet().getCellByPosition(col, row)
                    line.append(str(item.getFormula() or item.getString() or ""))
                rows.append(line)
            self.range_values = rows
        except Exception:
            self.selection = "A1"

    def write_cell(self, address: str, value: str) -> None:
        cell = self._sheet().getCellRangeByName(address).getCellByPosition(0, 0)
        if str(value).startswith("="):
            cell.setFormula(value)
        else:
            cell.setString(value)

    def write_table(self, origin: str, rows: list[list[str]]) -> None:
        start = self._sheet().getCellRangeByName(origin).getCellAddress()
        for r_index, line in enumerate(rows):
            for c_index, value in enumerate(line):
                cell = self._sheet().getCellByPosition(
                    start.Column + c_index, start.Row + r_index
                )
                cell.setString(str(value))


class UnoImpressDoc(ImpressDoc):
    def __init__(self, doc: Any) -> None:
        super().__init__()
        self.doc = doc
        self.undo = UnoUndo(doc)

    def add_slides(self, slides: list[dict[str, Any]]) -> None:
        pages = self.doc.getDrawPages()
        for spec in slides:
            page = pages.insertNewByIndex(pages.getCount())
            self._fill_page(page, spec)
            self.slides.append(spec)

    def _fill_page(self, page: Any, spec: dict[str, Any]) -> None:
        title = str(spec.get("title") or "Diapositive")
        bullets = spec.get("bullets") or []
        notes = str(spec.get("notes") or "")
        title_shape = _find_text_shape(page, 0)
        body_shape = _find_text_shape(page, 1)
        if title_shape is None:
            title_shape = self._make_shape(page, 1500, 800, 25000, 2500)
            page.add(title_shape)
        if body_shape is None:
            body_shape = self._make_shape(page, 1500, 4000, 25000, 12000)
            page.add(body_shape)
        title_shape.setString(title)
        body_shape.setString("\n".join(f"• {item}" for item in bullets))
        if notes:
            try:
                notes_page = page.getNotesPage()
                note_shape = _find_text_shape(notes_page, 1) or _find_text_shape(
                    notes_page, 0
                )
                if note_shape is not None:
                    note_shape.setString(notes)
            except Exception:
                pass

    def _make_shape(self, page: Any, x: int, y: int, w: int, h: int) -> Any:
        shape = self.doc.createInstance("com.sun.star.drawing.TextShape")
        shape.setPosition(_point(x, y))
        shape.setSize(_size(w, h))
        return shape


def wrap_document(doc: Any) -> WriterDoc | CalcDoc | ImpressDoc:
    kind = document_kind(doc)
    if kind == "writer":
        return UnoWriterDoc(doc)
    if kind == "calc":
        wrapped = UnoCalcDoc(doc)
        wrapped._sync()
        return wrapped
    return UnoImpressDoc(doc)


def _col_row(col: int, row: int) -> str:
    name = ""
    n = col
    while True:
        name = chr(ord("A") + (n % 26)) + name
        n = n // 26 - 1
        if n < 0:
            break
    return f"{name}{row + 1}"


def _find_text_shape(page: Any, index: int) -> Any:
    found = []
    try:
        count = page.getCount()
    except Exception:
        return None
    for i in range(count):
        shape = page.getByIndex(i)
        try:
            if shape.supportsService("com.sun.star.drawing.Text"):
                found.append(shape)
        except Exception:
            continue
    if 0 <= index < len(found):
        return found[index]
    return None


def _point(x: int, y: int) -> Any:
    from com.sun.star.awt import Point  # type: ignore

    point = Point()
    point.X = x
    point.Y = y
    return point


def _size(w: int, h: int) -> Any:
    from com.sun.star.awt import Size  # type: ignore

    size = Size()
    size.Width = w
    size.Height = h
    return size


def require_selection_text(doc: WriterDoc) -> str:
    text = doc.selected_text().strip()
    if not text:
        raise empty_selection("un passage de texte")
    return text
