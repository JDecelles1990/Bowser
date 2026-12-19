"""Programmatic Bowser 🔥 Dark Neon Glass app icon and system tray controller."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget


def create_bowser_icon(size: int = 64) -> QIcon:
    """Render a Dark Neon Glass obsidian rounded tile with ember rim and 🔥 flame."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    margin = max(2.0, size * 0.06)
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    radius = size * 0.24

    painter.setBrush(QColor("#0B0E17"))
    painter.setPen(QPen(QColor("#FF4D2E"), max(2.0, size * 0.055)))
    painter.drawRoundedRect(rect, radius, radius)

    font = QFont("Segoe UI Emoji")
    font.setPixelSize(int(size * 0.56))
    painter.setFont(font)
    painter.setPen(QColor("#F1F5F9"))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "🔥")
    painter.end()

    return QIcon(pixmap)


class BowserTrayIcon(QSystemTrayIcon):
    """Windows system tray icon (🔥) for background persistence and Alt+F8 toggle."""

    toggle_window_requested = Signal()
    overview_requested = Signal()
    command_palette_requested = Signal()
    startup_toggled = Signal(bool)
    quit_requested = Signal()

    def __init__(
        self,
        *,
        startup_enabled: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(create_bowser_icon(64), parent)
        self.setToolTip("Bowser 🔥 (Alt+F8 to Show / Hide)")

        parent_widget = parent if isinstance(parent, QWidget) else None
        self._menu = QMenu(parent_widget)

        self.toggle_action = QAction("🔥 Show / Hide Bowser (Alt+F8)", self._menu)
        self.toggle_action.triggered.connect(self.toggle_window_requested)

        self.overview_action = QAction("⊞ Workspaces & Tabs Overview (Alt+O)", self._menu)
        self.overview_action.triggered.connect(self.overview_requested)

        self.palette_action = QAction("⚡ Command Palette (Ctrl+Alt+K)", self._menu)
        self.palette_action.triggered.connect(self.command_palette_requested)

        self.startup_action = QAction("🚀 Start at Windows Startup", self._menu)
        self.startup_action.setCheckable(True)
        self.startup_action.setChecked(startup_enabled)
        self.startup_action.toggled.connect(self.startup_toggled)

        self.quit_action = QAction("× Quit Bowser", self._menu)
        self.quit_action.triggered.connect(self.quit_requested)

        self._menu.addAction(self.toggle_action)
        self._menu.addAction(self.overview_action)
        self._menu.addAction(self.palette_action)
        self._menu.addSeparator()
        self._menu.addAction(self.startup_action)
        self._menu.addSeparator()
        self._menu.addAction(self.quit_action)

        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)

    def set_startup_checked(self, enabled: bool) -> None:
        """Update the startup checkbox state without re-emitting `startup_toggled`."""
        self.startup_action.blockSignals(True)
        self.startup_action.setChecked(enabled)
        self.startup_action.blockSignals(False)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_window_requested.emit()
