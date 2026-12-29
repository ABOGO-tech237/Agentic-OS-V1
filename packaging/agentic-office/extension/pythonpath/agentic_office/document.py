# Adaptateurs de documents, mockables. GNU GPL v3.
"""Contrats Docs, Sheets et Slides, indépendants d'UNO."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class UndoSink(Protocol):
    def enter(self, title: str) -> None:
        ...

    def leave(self) -> None:
        ...


class MemoryUndo:
    def __init__(self) -> None:
        self.stack: list[str] = []
        self.open_title: str | None = None

    def enter(self, title: str) -> None:
        self.open_title = title

    def leave(self) -> None:
        if self.open_title:
            self.stack.append(self.open_title)
            self.open_title = None

    def undo(self) -> str | None:
        if not self.stack:
            return None
        return self.stack.pop()


@dataclass
class WriterDoc:
    text: str = ""
    selection: str = ""
    blocks: list[dict[str, Any]] = field(default_factory=list)
    undo: MemoryUndo = field(default_factory=MemoryUndo)

    def selected_text(self) -> str:
        return self.selection or self.text

    def replace_selection(self, value: str) -> None:
        if self.selection and self.selection in self.text:
            self.text = self.text.replace(self.selection, value, 1)
        elif self.selection:
            self.text = value
        else:
            self.text = (self.text + ("\n" if self.text else "") + value).strip()
        self.selection = value

    def append_text(self, value: str) -> None:
        self.text = (self.text + ("\n" if self.text else "") + value).strip()

    def apply_blocks(self, blocks: list[dict[str, Any]]) -> None:
        self.blocks = list(blocks)
        parts: list[str] = []
        for block in blocks:
            kind = str(block.get("type") or "paragraph")
            if kind == "heading":
                parts.append(str(block.get("text") or ""))
            elif kind == "table":
                rows = block.get("rows") or []
                for row in rows:
                    parts.append(" | ".join(str(cell) for cell in row))
            else:
                parts.append(str(block.get("text") or ""))
        self.text = "\n".join(part for part in parts if part)


@dataclass
class CalcDoc:
    cells: dict[str, str] = field(default_factory=dict)
    selection: str = "A1"
    selected_formula: str = ""
    sheet_name: str = "Feuille1"
    range_values: list[list[str]] = field(default_factory=list)
    undo: MemoryUndo = field(default_factory=MemoryUndo)

    def write_cell(self, address: str, value: str) -> None:
        self.cells[address] = value

    def write_table(self, origin: str, rows: list[list[str]]) -> None:
        col = origin[0]
        row = int(origin[1:] or "1")
        for r_index, line in enumerate(rows):
            for c_index, cell in enumerate(line):
                addr = f"{chr(ord(col) + c_index)}{row + r_index}"
                self.cells[addr] = str(cell)


@dataclass
class ImpressDoc:
    slides: list[dict[str, Any]] = field(default_factory=list)
    undo: MemoryUndo = field(default_factory=MemoryUndo)

    def add_slides(self, slides: list[dict[str, Any]]) -> None:
        self.slides.extend(slides)
