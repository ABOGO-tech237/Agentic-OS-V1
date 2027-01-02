# Mise en page GTK4 pure d’Agentic Chat. GNU GPL v3.
"""Colonne centrée et panneau de journal à largeur fixe."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gsk, Graphene, Gtk  # noqa: E402

COMPACT_BELOW = 1280
JOURNAL_WIDE = 312
JOURNAL_NARROW = 280
SIDEBAR_OPEN = 260
SIDEBAR_RAIL = 56
THREAD_MIN = 480
REVEAL_MS = 160


class MaxWidthBox(Gtk.Widget):
    """Colonne centrée limitée à 760 px."""

    def __init__(self, child: Gtk.Widget, maximum: int = 760) -> None:
        super().__init__()
        self._child: Gtk.Widget | None = child
        self._max = maximum
        child.set_parent(self)
        self.set_hexpand(True)

    def do_measure(self, orientation: Gtk.Orientation, for_size: int):
        if self._child is None:
            return (0, 0, -1, -1)
        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum, natural, _mb, _nb = self._child.measure(orientation, for_size)
            # Le composeur peut mesurer 613 px. La colonne accepte la largeur proposée.
            floor = min(minimum, 160) if minimum > 0 else minimum
            capped = min(natural, self._max) if natural > 0 else natural
            return (floor, capped, -1, -1)
        child_for = for_size if for_size < 0 else min(for_size, self._max)
        minimum, natural, _mb, _nb = self._child.measure(orientation, child_for)
        return (minimum, natural, -1, -1)

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        if self._child is None:
            return
        child_w = min(width, self._max)
        x = (width - child_w) // 2
        transform = None
        if x:
            point = Graphene.Point()
            point.init(float(x), 0.0)
            transform = Gsk.Transform.new().translate(point)
        self._child.allocate(child_w, height, baseline, transform)

    def do_dispose(self) -> None:
        if self._child is not None:
            self._child.unparent()
            self._child = None
        Gtk.Widget.do_dispose(self)


class FixedEndPaned(Gtk.Paned):
    """Gtk.Paned dont le volet de fin garde une largeur fixe."""

    def __init__(self, end_width: int) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self._end_width = end_width
        self.set_resize_start_child(True)
        self.set_resize_end_child(False)
        self.set_shrink_start_child(True)
        self.set_shrink_end_child(False)
        self.add_css_class("journal-paned")

    def set_end_width(self, end_width: int) -> None:
        self._end_width = end_width

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        Gtk.Paned.do_size_allocate(self, width, height, baseline)
        target = max(0, width - self._end_width)
        if self.get_position() != target:
            self.set_position(target)
