"""Floating Dark Neon Glass AI Preview Popover for local Ollama micro-skills (Ctrl+Alt+I)."""

from __future__ import annotations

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

from src.core.ollama_actions import get_action_spec, list_action_specs
from src.ui.overlays import _make_emoji_btn


class AIPopover(QFrame):
    """Read-only floating Neon Glass AI Preview Popover (never mutates page forms)."""

    action_requested = Signal(str)
    rerun_requested = Signal()
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AIPopover")
        self.setFixedSize(520, 420)

        self._active_action_id: str = "summarize_page"
        self._ollama_online: bool = False
        self._raw_output: str = ""
        self._action_buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        title_lbl = QLabel("✨ Bowser AI", self)
        title_lbl.setProperty("class", "SectionTitle")

        self.status_badge = QLabel("○ Offline", self)
        self.status_badge.setObjectName("OllamaStatusBadge")
        self.status_badge.setProperty("online", False)

        self.copy_btn = _make_emoji_btn("📋", "Copy AI output to clipboard", self, object_name="AICopyBtn")
        self.rerun_btn = _make_emoji_btn("🔄", "Re-run current AI micro-skill", self, object_name="AIRerunBtn")
        self.close_btn = _make_emoji_btn("×", "Close AI Popover (Esc)", self, object_name="AICloseBtn")

        self.copy_btn.clicked.connect(self.copy_output)
        self.rerun_btn.clicked.connect(self.rerun_requested)
        self.close_btn.clicked.connect(self._close)

        header.addWidget(title_lbl)
        header.addWidget(self.status_badge)
        header.addStretch(1)
        header.addWidget(self.copy_btn)
        header.addWidget(self.rerun_btn)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        for spec in list_action_specs():
            btn = QPushButton(f"{spec.emoji} {spec.label.split()[0]}", self)
            btn.setProperty("class", "AIActionChip")
            btn.setProperty("active", spec.action_id == self._active_action_id)
            btn.setToolTip(spec.label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, aid=spec.action_id: self._on_chip_clicked(aid)
            )
            chips_row.addWidget(btn)
            self._action_buttons[spec.action_id] = btn
        root.addLayout(chips_row)

        self.context_lbl = QLabel("Select a micro-skill to analyze the active page.", self)
        self.context_lbl.setProperty("class", "MutedLabel")
        root.addWidget(self.context_lbl)

        self.output_view = QTextEdit(self)
        self.output_view.setObjectName("AIOutputViewer")
        self.output_view.setReadOnly(True)
        self.output_view.setPlaceholderText("Ollama output appears here (read-only preview)...")
        root.addWidget(self.output_view, stretch=1)

    @property
    def active_action_id(self) -> str:
        return self._active_action_id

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
        for aid, btn in self._action_buttons.items():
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

    def _close(self) -> None:
        self.hide()
        self.dismissed.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._close()
            event.accept()
            return
        super().keyPressEvent(event)
