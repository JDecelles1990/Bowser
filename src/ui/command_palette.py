"""Centered Dark Neon Glass Unified Command Palette (Ctrl+Alt+K)."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.core.command_palette import (
    CATEGORY_LABELS,
    PaletteItem,
    filter_palette_items,
)
from src.ui.overlays import _make_emoji_btn


class _PaletteItemCard(QFrame):
    """Clickable row rendering a single Command Palette match."""

    activated = Signal(object)

    def __init__(self, item: PaletteItem, *, selected: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setObjectName("PaletteItemCard")
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 7, 10, 7)
        row.setSpacing(8)

        emoji_lbl = QLabel(item.emoji, self)
        emoji_lbl.setFixedWidth(22)
        emoji_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        title_lbl = QLabel(item.title, self)
        title_lbl.setProperty("class", "SectionTitle")
        sub_lbl = QLabel(item.subtitle, self)
        sub_lbl.setProperty("class", "MutedLabel")
        text_col.addWidget(title_lbl)
        if item.subtitle:
            text_col.addWidget(sub_lbl)

        cat_lbl = QLabel(CATEGORY_LABELS.get(item.category, item.category), self)
        cat_lbl.setObjectName("MemoryModeBadge")

        row.addWidget(emoji_lbl)
        row.addLayout(text_col, stretch=1)
        row.addWidget(cat_lbl)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.item)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class CommandPalette(QFrame):
    """Centered floating Neon Glass modal filtering 5 unified Bowser providers."""

    item_executed = Signal(object)
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CommandPalette")
        self.setFixedSize(640, 470)

        self._all_items: list[PaletteItem] = []
        self._filtered_items: list[PaletteItem] = []
        self._cards: list[_PaletteItemCard] = []
        self._selected_index: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        title_lbl = QLabel("⚡ Command Palette", self)
        title_lbl.setProperty("class", "SectionTitle")
        hint_lbl = QLabel("@ Tabs · ★/* Favs · > Cmds · # Memory · ? AI", self)
        hint_lbl.setProperty("class", "MutedLabel")
        close_btn = _make_emoji_btn("×", "Close Command Palette (Esc)", self)
        close_btn.clicked.connect(self._close)

        header.addWidget(title_lbl)
        header.addStretch(1)
        header.addWidget(hint_lbl)
        header.addWidget(close_btn)
        root.addLayout(header)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("PaletteSearchInput")
        self.search_input.setPlaceholderText(
            "Type to search or prefix with @, ★/*, >, #, ?..."
        )
        self.search_input.textChanged.connect(self._apply_filter)
        self.search_input.returnPressed.connect(self.execute_selected)
        root.addWidget(self.search_input)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._list_host = QWidget(self._scroll)
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(6)
        self._list_layout.addStretch(1)
        self._scroll.setWidget(self._list_host)
        root.addWidget(self._scroll, stretch=1)

    @property
    def filtered_items(self) -> list[PaletteItem]:
        return list(self._filtered_items)

    @property
    def selected_index(self) -> int:
        return self._selected_index

    def open_with_items(self, items: Sequence[PaletteItem], *, initial_query: str = "") -> None:
        self._all_items = list(items)
        self.search_input.blockSignals(True)
        self.search_input.setText(initial_query)
        self.search_input.blockSignals(False)
        self._apply_filter(initial_query)
        self.show()
        self.raise_()
        self.search_input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_input.selectAll()

    def _apply_filter(self, raw_query: str) -> None:
        self._filtered_items = filter_palette_items(raw_query, self._all_items, limit=30)
        self._selected_index = 0

        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._cards.clear()

        if not self._filtered_items:
            empty = QLabel("No matching commands, tabs, favorites, or memory items.", self._list_host)
            empty.setProperty("class", "MutedLabel")
            self._list_layout.addWidget(empty)
        else:
            for idx, pitem in enumerate(self._filtered_items):
                card = _PaletteItemCard(pitem, selected=(idx == 0), parent=self._list_host)
                card.activated.connect(self._on_item_activated)
                self._list_layout.addWidget(card)
                self._cards.append(card)

        self._list_layout.addStretch(1)

    def execute_selected(self) -> None:
        if not self._filtered_items:
            return
        idx = max(0, min(self._selected_index, len(self._filtered_items) - 1))
        chosen = self._filtered_items[idx]
        self.hide()
        self.item_executed.emit(chosen)

    def _on_item_activated(self, item: PaletteItem) -> None:
        self.hide()
        self.item_executed.emit(item)

    def _move_selection(self, delta: int) -> None:
        if not self._cards:
            return
        self._cards[self._selected_index].set_selected(False)
        self._selected_index = (self._selected_index + delta) % len(self._cards)
        target = self._cards[self._selected_index]
        target.set_selected(True)
        self._scroll.ensureWidgetVisible(target)

    def _close(self) -> None:
        self.hide()
        self.dismissed.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._close()
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            self._move_selection(+1)
            event.accept()
            return
        if key == Qt.Key.Key_Up:
            self._move_selection(-1)
            event.accept()
            return
        super().keyPressEvent(event)
