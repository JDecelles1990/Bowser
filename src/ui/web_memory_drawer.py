"""Floating Dark Neon Glass Hybrid Web Memory Drawer (Ctrl+Alt+M)."""

from __future__ import annotations

import html
from typing import Literal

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

from src.core.models import WebMemoryHit
from src.ui.overlays import _make_emoji_btn

_HIGHLIGHT_OPEN = "\x00B\x00"
_HIGHLIGHT_CLOSE = "\x00/B\x00"


def format_snippet_richtext(snippet: str) -> str:
    """Safely convert FTS5 `<b>...</b>` snippets into escaped Qt rich text."""
    raw = (snippet or "").strip()
    if len(raw) > 260:
        raw = raw[:257] + "..."
    sentinel = raw.replace("<b>", _HIGHLIGHT_OPEN).replace("</b>", _HIGHLIGHT_CLOSE)
    escaped = html.escape(sentinel)
    return escaped.replace(_HIGHLIGHT_OPEN, "<b>").replace(_HIGHLIGHT_CLOSE, "</b>")


class _MemoryHitCard(QFrame):
    """Clickable search result card inside WebMemoryDrawer."""

    activated = Signal(str, str)

    def __init__(self, hit: WebMemoryHit, *, selected: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.hit = hit
        self.setObjectName("MemoryHitCard")
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)

        title_lbl = QLabel(hit.title or hit.url, self)
        title_lbl.setProperty("class", "SectionTitle")
        title_lbl.setWordWrap(False)

        ws_badge = QLabel(hit.workspace_name, self)
        ws_badge.setProperty("class", "MutedLabel")
        ws_badge.setStyleSheet(
            f"border: 1px solid {hit.workspace_accent}; border-radius: 6px; padding: 1px 6px;"
        )

        top.addWidget(title_lbl, stretch=1)
        top.addWidget(ws_badge)

        meta_lbl = QLabel(
            f"{hit.domain} · {hit.updated_at[:16].replace('T', ' ')} · {hit.match_source.upper()}",
            self,
        )
        meta_lbl.setProperty("class", "MutedLabel")

        snippet_lbl = QLabel(format_snippet_richtext(hit.snippet_html), self)
        snippet_lbl.setTextFormat(Qt.TextFormat.RichText)
        snippet_lbl.setWordWrap(True)
        snippet_lbl.setProperty("class", "MutedLabel")

        layout.addLayout(top)
        layout.addWidget(meta_lbl)
        layout.addWidget(snippet_lbl)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.hit.url, self.hit.title)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class WebMemoryDrawer(QFrame):
    """Floating Neon Glass drawer for instant FTS5 + semantic Web Memory recall."""

    result_selected = Signal(str, str)
    query_changed = Signal(str)
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WebMemoryDrawer")
        self.setFixedSize(580, 460)

        self._hits: list[WebMemoryHit] = []
        self._cards: list[_MemoryHitCard] = []
        self._selected_index: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        title_lbl = QLabel("🧠 Web Memory", self)
        title_lbl.setProperty("class", "SectionTitle")

        self.mode_badge = QLabel("FTS5", self)
        self.mode_badge.setObjectName("MemoryModeBadge")
        self.mode_badge.setToolTip("Active Web Memory ranking mode")

        self.close_btn = _make_emoji_btn("×", "Close Web Memory (Esc)", self)
        self.close_btn.clicked.connect(self._close)

        header.addWidget(title_lbl)
        header.addWidget(self.mode_badge)
        header.addStretch(1)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("MemorySearchInput")
        self.search_input.setPlaceholderText(
            "Search visited pages (Enter to open · ↑/↓ to select · Esc to close)..."
        )
        self.search_input.textChanged.connect(self.query_changed)
        self.search_input.returnPressed.connect(self.open_selected)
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
    def selected_index(self) -> int:
        return self._selected_index

    @property
    def hits(self) -> list[WebMemoryHit]:
        return list(self._hits)

    def open_drawer(self) -> None:
        self.show()
        self.raise_()
        self.search_input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_input.selectAll()

    def set_results(
        self,
        hits: list[WebMemoryHit],
        mode: Literal["hybrid", "fts5"] = "fts5",
    ) -> None:
        """Render search hits and ranking mode badge without reflowing main viewports."""
        self._hits = list(hits)
        self.mode_badge.setText("Hybrid RRF" if mode == "hybrid" else "FTS5")
        self._selected_index = 0

        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._cards.clear()

        if not hits:
            empty = QLabel("No matching Web Memory snapshots yet.", self._list_host)
            empty.setProperty("class", "MutedLabel")
            self._list_layout.addWidget(empty)
        else:
            for idx, hit in enumerate(hits):
                card = _MemoryHitCard(hit, selected=(idx == 0), parent=self._list_host)
                card.activated.connect(self._on_hit_activated)
                self._list_layout.addWidget(card)
                self._cards.append(card)

        self._list_layout.addStretch(1)

    def open_selected(self) -> None:
        if not self._hits:
            return
        idx = max(0, min(self._selected_index, len(self._hits) - 1))
        chosen = self._hits[idx]
        self.hide()
        self.result_selected.emit(chosen.url, chosen.title)

    def _on_hit_activated(self, url: str, title: str) -> None:
        self.hide()
        self.result_selected.emit(url, title)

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
