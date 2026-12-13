"""Floating Dark Neon Glass Sanitized Evidence Capture Popover (Ctrl+Alt+S)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from src.core.models import CaptureArtifact
from src.ui.overlays import _make_emoji_btn


class CapturePopover(QFrame):
    """Floating preview popover for 85% JPEG sanitized evidence captures."""

    copy_jpeg_requested = Signal()
    copy_markdown_requested = Signal()
    save_requested = Signal()
    toggle_redaction_requested = Signal(bool)
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CapturePopover")
        self.setFixedSize(460, 390)
        self._artifact: CaptureArtifact | None = None
        self._redaction_enabled: bool = True

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        self._title_lbl = QLabel("📸 Evidence Capture", self)
        self._title_lbl.setProperty("class", "SectionTitle")

        self.copy_jpeg_btn = _make_emoji_btn(
            "📋",
            "Copy 85% JPEG to Clipboard (paste directly into T-Notes)",
            self,
            object_name="CaptureCopyJpegBtn",
        )
        self.copy_md_btn = _make_emoji_btn(
            "📝",
            "Copy Markdown Citation + Save Handoff Bundle",
            self,
            object_name="CaptureCopyMdBtn",
        )
        self.save_btn = _make_emoji_btn(
            "💾",
            "Save 85% JPEG to captures folder",
            self,
            object_name="CaptureSaveBtn",
        )
        self.redact_btn = _make_emoji_btn(
            "👁️",
            "Redaction ON — click to re-capture unredacted",
            self,
            object_name="CaptureRedactBtn",
        )
        self.redact_btn.setProperty("active", True)
        self.close_btn = _make_emoji_btn(
            "×",
            "Dismiss Capture Preview (Esc)",
            self,
            object_name="CaptureCloseBtn",
        )

        self.copy_jpeg_btn.clicked.connect(self.copy_jpeg_requested)
        self.copy_md_btn.clicked.connect(self.copy_markdown_requested)
        self.save_btn.clicked.connect(self.save_requested)
        self.redact_btn.clicked.connect(self._on_toggle_redaction)
        self.close_btn.clicked.connect(self._close)

        header.addWidget(self._title_lbl)
        header.addStretch(1)
        header.addWidget(self.copy_jpeg_btn)
        header.addWidget(self.copy_md_btn)
        header.addWidget(self.save_btn)
        header.addWidget(self.redact_btn)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self.preview_label = QLabel("Capturing...", self)
        self.preview_label.setObjectName("CapturePreviewLabel")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(250)
        root.addWidget(self.preview_label, stretch=1)

        self.meta_label = QLabel("", self)
        self.meta_label.setProperty("class", "MutedLabel")
        self.meta_label.setWordWrap(True)
        root.addWidget(self.meta_label)

    @property
    def artifact(self) -> CaptureArtifact | None:
        return self._artifact

    @property
    def redaction_enabled(self) -> bool:
        return self._redaction_enabled

    def set_artifact(self, artifact: CaptureArtifact) -> None:
        self._artifact = artifact
        self._redaction_enabled = artifact.redacted
        self.redact_btn.setProperty("active", artifact.redacted)
        self.redact_btn.style().unpolish(self.redact_btn)
        self.redact_btn.style().polish(self.redact_btn)
        self.redact_btn.setToolTip(
            "Redaction ON — click to re-capture unredacted"
            if artifact.redacted
            else "Redaction OFF — click to re-capture with CSS blur"
        )

        pix = QPixmap()
        if pix.loadFromData(artifact.jpeg_bytes, "JPG"):
            scaled = pix.scaled(
                428,
                250,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)
        else:
            self.preview_label.setText("Preview ready")

        kb = len(artifact.jpeg_bytes) / 1024.0
        badge = "[REDACTED]" if artifact.redacted else "[UNREDACTED]"
        self.meta_label.setText(
            f"{artifact.domain} · {artifact.workspace_name} · {badge} · {kb:.1f} KB"
        )
        self.show()
        self.raise_()

    def _on_toggle_redaction(self) -> None:
        next_state = not self._redaction_enabled
        self.toggle_redaction_requested.emit(next_state)

    def _close(self) -> None:
        self.hide()
        self.dismissed.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._close()
            event.accept()
            return
        super().keyPressEvent(event)
