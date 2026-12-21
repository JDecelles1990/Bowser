"""Unified Dark Neon Glass TabPreviewCard shared by LeftTabRail and FloatingFaviconBubble."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics, QKeyEvent, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.core.models import Tab
from src.ui.overlays import _make_emoji_btn

PREVIEW_THUMB_WIDTH = 276
PREVIEW_THUMB_HEIGHT = 155

PreviewCardMode = Literal["rail", "bubble"]


def _load_pixmap(raw_bytes: bytes | None) -> QPixmap | None:
    if not raw_bytes:
        return None
    pixmap = QPixmap()
    if not pixmap.loadFromData(raw_bytes):
        return None
    if pixmap.isNull():
        return None
    return pixmap


class TabPreviewCard(QFrame):
    """Floating Neon Glass preview card showing thumbnail, title, URL, and compact actions."""

    copy_url_requested = Signal(str)
    close_tab_requested = Signal(int)
    mute_tab_requested = Signal(int)
    detach_tab_requested = Signal(int)
    restore_requested = Signal()
    dismissed = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        mode: PreviewCardMode = "rail",
    ) -> None:
        super().__init__(parent)
        self.mode: PreviewCardMode = mode
        self.setObjectName("TabPreviewCard")
        self.setFixedWidth(300)
        self.setMouseTracking(True)
        self.current_tab_id: int | None = None
        self.current_url: str = ""

        if mode == "bubble":
            self.setWindowFlags(
                Qt.WindowType.Tool
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
            )
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        self.thumb_label = QLabel(self)
        self.thumb_label.setObjectName("TabPreviewThumb")
        self.thumb_label.setFixedSize(PREVIEW_THUMB_WIDTH, PREVIEW_THUMB_HEIGHT)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setProperty("placeholder", True)
        self.thumb_label.setText("🌐 Preview pending")
        root.addWidget(self.thumb_label)

        self.title_label = QLabel(self)
        self.title_label.setProperty("class", "SectionTitle")
        self.title_label.setWordWrap(False)
        root.addWidget(self.title_label)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(6)

        self.url_label = QLabel(self)
        self.url_label.setProperty("class", "MutedLabel")
        self.url_label.setWordWrap(False)
        footer.addWidget(self.url_label, stretch=1)

        self.mute_btn = _make_emoji_btn(
            "🔊",
            "Mute / unmute tab (Alt+M)",
            self,
            object_name="PreviewMuteTabBtn",
        )
        self.mute_btn.clicked.connect(self._on_mute_clicked)
        self.mute_btn.hide()

        self.copy_url_btn = _make_emoji_btn(
            "📋",
            "Copy link",
            self,
            object_name="PreviewCopyUrlBtn",
        )
        self.copy_url_btn.clicked.connect(self._on_copy_clicked)

        if mode == "bubble":
            self.detach_or_restore_btn = _make_emoji_btn(
                "↗",
                "Restore full window",
                self,
                object_name="PreviewRestoreBtn",
            )
            self.detach_or_restore_btn.clicked.connect(self._on_restore_clicked)
            close_tip = "Close window"
        else:
            self.detach_or_restore_btn = _make_emoji_btn(
                "↗",
                "Detach tab to new window (Alt+Shift+D)",
                self,
                object_name="PreviewDetachTabBtn",
            )
            self.detach_or_restore_btn.clicked.connect(self._on_detach_clicked)
            close_tip = "Close tab"

        self.close_tab_btn = _make_emoji_btn(
            "×",
            close_tip,
            self,
            object_name="PreviewCloseTabBtn",
        )
        self.close_tab_btn.clicked.connect(self._on_close_clicked)

        footer.addWidget(self.mute_btn)
        footer.addWidget(self.copy_url_btn)
        footer.addWidget(self.detach_or_restore_btn)
        footer.addWidget(self.close_tab_btn)
        root.addLayout(footer)

    def show_for(
        self,
        tab: Tab,
        thumb_bytes: bytes | None,
        *,
        is_audible: bool = False,
        is_muted: bool = False,
        can_detach: bool = True,
    ) -> None:
        """Populate preview card metadata, audio toggle, detach/restore state, and thumbnail."""
        self.current_tab_id = tab.id
        self.current_url = tab.url or "about:blank"
        if is_muted:
            self.mute_btn.setText("🔇")
            self.mute_btn.setToolTip("Unmute tab (Alt+M)")
            self.mute_btn.show()
        elif is_audible:
            self.mute_btn.setText("🔊")
            self.mute_btn.setToolTip("Mute tab (Alt+M)")
            self.mute_btn.show()
        else:
            self.mute_btn.hide()

        if self.mode == "rail":
            self.detach_or_restore_btn.setEnabled(bool(can_detach))
            self.detach_or_restore_btn.setToolTip(
                "Detach tab to new window (Alt+Shift+D)"
                if can_detach
                else "Single-tab window — use Bubble Mode (Alt+B)"
            )
        else:
            self.detach_or_restore_btn.setEnabled(True)
            self.detach_or_restore_btn.setToolTip("Restore full window")

        pixmap = _load_pixmap(thumb_bytes)
        if pixmap is not None:
            scaled = pixmap.scaled(
                PREVIEW_THUMB_WIDTH,
                PREVIEW_THUMB_HEIGHT,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            if scaled.width() > PREVIEW_THUMB_WIDTH or scaled.height() > PREVIEW_THUMB_HEIGHT:
                crop_x = max(0, (scaled.width() - PREVIEW_THUMB_WIDTH) // 2)
                crop_y = max(0, (scaled.height() - PREVIEW_THUMB_HEIGHT) // 2)
                scaled = scaled.copy(crop_x, crop_y, PREVIEW_THUMB_WIDTH, PREVIEW_THUMB_HEIGHT)
            self.thumb_label.setPixmap(scaled)
            self.thumb_label.setText("")
            self.thumb_label.setProperty("placeholder", False)
        else:
            self.thumb_label.clear()
            self.thumb_label.setText("🌐 Preview pending")
            self.thumb_label.setProperty("placeholder", True)

        style = self.thumb_label.style()
        if style is not None:
            style.unpolish(self.thumb_label)
            style.polish(self.thumb_label)

        full_title = tab.title or self.current_url
        title_fm = QFontMetrics(self.title_label.font())
        self.title_label.setText(
            title_fm.elidedText(full_title, Qt.TextElideMode.ElideRight, PREVIEW_THUMB_WIDTH)
        )
        self.title_label.setToolTip(full_title)

        url_fm = QFontMetrics(self.url_label.font())
        self.url_label.setText(
            url_fm.elidedText(self.current_url, Qt.TextElideMode.ElideRight, 168)
        )
        self.url_label.setToolTip(self.current_url)

        self.adjustSize()
        self.show()
        self.raise_()

    def _on_mute_clicked(self) -> None:
        if self.current_tab_id is not None:
            self.mute_tab_requested.emit(self.current_tab_id)

    def _on_copy_clicked(self) -> None:
        if self.current_url:
            self.copy_url_requested.emit(self.current_url)

    def _on_detach_clicked(self) -> None:
        if self.current_tab_id is not None and self.detach_or_restore_btn.isEnabled():
            self.detach_tab_requested.emit(self.current_tab_id)

    def _on_restore_clicked(self) -> None:
        self.hide()
        self.restore_requested.emit()

    def _on_close_clicked(self) -> None:
        if self.current_tab_id is not None:
            self.close_tab_requested.emit(self.current_tab_id)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.dismissed.emit()
            event.accept()
            return
        super().keyPressEvent(event)
