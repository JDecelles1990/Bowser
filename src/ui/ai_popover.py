"""Floating Dark Neon Glass AI Preview Popover for local Ollama micro-skills (Ctrl+Alt+I)."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.core.ollama_actions import (
    get_action_spec,
    list_page_action_specs,
    list_selection_action_specs,
)
from src.ui.overlays import _make_emoji_btn

AIPopoverMode = Literal["page", "selection"]

_SELECTION_CHIP_LABELS: dict[str, str] = {
    "explain_selection": "💡 Explain",
    "translate_fr_to_en": "FR → EN",
    "translate_en_to_fr": "EN → FR",
    "explain_and_translate": "✨ Both",
}


class AIPopover(QFrame):
    """Read-only floating Neon Glass AI Preview Popover (never mutates page forms)."""

    action_requested = Signal(str)
    rerun_requested = Signal()
    search_selection_requested = Signal(str)
    read_aloud_requested = Signal(str)
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AIPopover")
        self.setFixedSize(520, 420)

        self._mode: AIPopoverMode = "page"
        self._active_action_id: str = "summarize_page"
        self._selection_snapshot: str = ""
        self._anchor_global_pos: tuple[int, int] | None = None
        self._result_cache: dict[tuple[str, str], str] = {}
        self._ollama_online: bool = False
        self._raw_output: str = ""
        self._action_buttons: dict[str, QPushButton] = {}
        self._selection_buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        title_lbl = QLabel("✨ Bowser AI", self)
        title_lbl.setProperty("class", "SectionTitle")

        self.status_badge = QLabel("○ Offline", self)
        self.status_badge.setObjectName("OllamaStatusBadge")
        self.status_badge.setProperty("online", False)

        self.search_btn = _make_emoji_btn(
            "🔍",
            "Search selection on Google in Side Panel (Ctrl+Alt+G)",
            self,
            object_name="AISearchSelectionBtn",
        )
        self.search_btn.hide()
        self.copy_btn = _make_emoji_btn(
            "📋",
            "Copy AI output to clipboard",
            self,
            object_name="AICopyBtn",
        )
        self.read_aloud_btn = _make_emoji_btn(
            "🔊",
            "Read AI result aloud in TTS/STT",
            self,
            object_name="AIReadAloudBtn",
        )
        self.rerun_btn = _make_emoji_btn(
            "🔄",
            "Re-run current AI micro-skill",
            self,
            object_name="AIRerunBtn",
        )
        self.close_btn = _make_emoji_btn(
            "×",
            "Close AI Popover (Esc)",
            self,
            object_name="AICloseBtn",
        )

        self.search_btn.clicked.connect(self._on_search_selection_clicked)
        self.copy_btn.clicked.connect(self.copy_output)
        self.read_aloud_btn.clicked.connect(self._on_read_aloud_clicked)
        self.rerun_btn.clicked.connect(self.rerun_requested)
        self.close_btn.clicked.connect(self._close)

        header.addWidget(title_lbl)
        header.addWidget(self.status_badge)
        header.addStretch(1)
        header.addWidget(self.search_btn)
        header.addWidget(self.copy_btn)
        header.addWidget(self.read_aloud_btn)
        header.addWidget(self.rerun_btn)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        # Page mode chip bar (existing 5 actions)
        self._page_chips_host = QWidget(self)
        chips_row = QHBoxLayout(self._page_chips_host)
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        for spec in list_page_action_specs():
            btn = QPushButton(f"{spec.emoji} {spec.label.split()[0]}", self._page_chips_host)
            btn.setProperty("class", "AIActionChip")
            btn.setProperty("active", spec.action_id == self._active_action_id)
            btn.setToolTip(spec.label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, aid=spec.action_id: self._on_chip_clicked(aid)
            )
            chips_row.addWidget(btn)
            self._action_buttons[spec.action_id] = btn
        root.addWidget(self._page_chips_host)

        # Selection mode chip bar (4 focused Explain & EN⇄FR Translate actions)
        self._selection_chips_host = QWidget(self)
        sel_chips_row = QHBoxLayout(self._selection_chips_host)
        sel_chips_row.setContentsMargins(0, 0, 0, 0)
        sel_chips_row.setSpacing(6)
        for spec in list_selection_action_specs():
            label = _SELECTION_CHIP_LABELS.get(spec.action_id, f"{spec.emoji} {spec.label}")
            btn = QPushButton(label, self._selection_chips_host)
            btn.setProperty("class", "AIActionChip")
            btn.setProperty("active", False)
            btn.setToolTip(spec.label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, aid=spec.action_id: self._on_chip_clicked(aid)
            )
            sel_chips_row.addWidget(btn)
            self._selection_buttons[spec.action_id] = btn
        self._selection_chips_host.hide()
        root.addWidget(self._selection_chips_host)

        self.selection_quote_lbl = QLabel("", self)
        self.selection_quote_lbl.setObjectName("AISelectionQuote")
        self.selection_quote_lbl.setWordWrap(True)
        self.selection_quote_lbl.setMaximumHeight(44)
        self.selection_quote_lbl.hide()
        root.addWidget(self.selection_quote_lbl)

        self.context_lbl = QLabel("Select a micro-skill to analyze the active page.", self)
        self.context_lbl.setProperty("class", "MutedLabel")
        root.addWidget(self.context_lbl)

        self.output_view = QTextEdit(self)
        self.output_view.setObjectName("AIOutputViewer")
        self.output_view.setReadOnly(True)
        self.output_view.setPlaceholderText("Ollama output appears here (read-only preview)...")
        root.addWidget(self.output_view, stretch=1)

    @property
    def mode(self) -> AIPopoverMode:
        return self._mode

    @property
    def active_action_id(self) -> str:
        return self._active_action_id

    @property
    def selection_snapshot(self) -> str:
        return self._selection_snapshot

    @property
    def anchor_global_pos(self) -> tuple[int, int] | None:
        return self._anchor_global_pos

    def selection_chip(self, action_id: str) -> QPushButton | None:
        return self._selection_buttons.get(action_id)

    def enter_selection_mode(
        self,
        selected_text: str,
        *,
        anchor_global_pos: tuple[int, int] | None = None,
    ) -> None:
        """Switch popover into Selection Mode with a snapshotted highlight and optional anchor."""
        cleaned = (selected_text or "").strip()
        if cleaned != self._selection_snapshot:
            self._result_cache.clear()
        self._mode = "selection"
        self._selection_snapshot = cleaned
        self._anchor_global_pos = anchor_global_pos

        compact = " ".join(cleaned.split())
        preview = compact if len(compact) <= 120 else compact[:117] + "…"
        self.selection_quote_lbl.setText(f"“{preview}”")
        self.selection_quote_lbl.setToolTip(cleaned[:1200])
        self.selection_quote_lbl.show()
        self.search_btn.show()
        self._page_chips_host.hide()
        self._selection_chips_host.show()

    def enter_page_mode(self) -> None:
        """Switch popover back to standard Page Mode."""
        self._mode = "page"
        self._selection_snapshot = ""
        self._anchor_global_pos = None
        self._result_cache.clear()
        self.selection_quote_lbl.hide()
        self.search_btn.hide()
        self._selection_chips_host.hide()
        self._page_chips_host.show()

    def get_cached_result(self, selection: str, action_id: str) -> str | None:
        return self._result_cache.get((selection, action_id))

    def store_cached_result(self, selection: str, action_id: str, display_text: str) -> None:
        self._result_cache[(selection, action_id)] = display_text

    def invalidate_cached_result(self, selection: str, action_id: str) -> None:
        self._result_cache.pop((selection, action_id), None)

    def set_online_status(self, online: bool, *, models: tuple[str, ...] = ()) -> None:
        self._ollama_online = online
        self.status_badge.setText("● Online" if online else "○ Offline")
        self.status_badge.setProperty("online", online)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        if online and models:
            self.status_badge.setToolTip("Ollama running: " + ", ".join(models[:6]))
        elif online:
            self.status_badge.setToolTip("Ollama daemon reachable at 127.0.0.1:11434")
        else:
            self.status_badge.setToolTip("Ollama offline (127.0.0.1:11434 unreachable)")

    def set_active_action(self, action_id: str) -> None:
        self._active_action_id = action_id
        for mapping in (self._action_buttons, self._selection_buttons):
            for aid, btn in mapping.items():
                btn.setProperty("active", aid == action_id)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

    def show_loading(self, action_id: str, source_label: str = "") -> None:
        self.set_active_action(action_id)
        spec = get_action_spec(action_id)
        suffix = f" ({source_label})" if source_label else ""
        self.context_lbl.setText(f"Running {spec.emoji} {spec.label}{suffix}...")
        self._raw_output = ""
        self.output_view.setPlainText("Thinking locally via Ollama (qwen3.5:4b)...")
        self.show()
        self.raise_()

    def show_result(self, action_id: str, text: str, source_label: str = "") -> None:
        self.set_active_action(action_id)
        spec = get_action_spec(action_id)
        suffix = f" ({source_label})" if source_label else ""
        self.context_lbl.setText(f"{spec.emoji} {spec.label}{suffix}")
        self._raw_output = text
        self.output_view.setPlainText(text)
        self.show()
        self.raise_()

    def show_error(self, action_id: str, message: str) -> None:
        self.set_active_action(action_id)
        spec = get_action_spec(action_id)
        self.context_lbl.setText(f"{spec.emoji} {spec.label} — unavailable")
        self._raw_output = message
        self.output_view.setPlainText(message)
        self.show()
        self.raise_()

    def copy_output(self) -> None:
        text = self.output_view.toPlainText().strip()
        if not text:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)

    def _on_chip_clicked(self, action_id: str) -> None:
        self.set_active_action(action_id)
        self.action_requested.emit(action_id)

    def _on_search_selection_clicked(self) -> None:
        if self._selection_snapshot:
            self.search_selection_requested.emit(self._selection_snapshot)

    def _on_read_aloud_clicked(self) -> None:
        text = self.output_view.toPlainText().strip()
        if text:
            self.read_aloud_requested.emit(text)

    def _close(self) -> None:
        self._result_cache.clear()
        self._anchor_global_pos = None
        self.hide()
        self.dismissed.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._close()
            event.accept()
            return
        super().keyPressEvent(event)
