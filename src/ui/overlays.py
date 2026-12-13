"""Direct-child floating Dark Neon Glass overlays for MainWindow."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src import BRAND_DISPLAY
from src.core.models import SideApp


def _make_emoji_btn(
    emoji: str,
    tooltip: str,
    parent: QWidget,
    *,
    object_name: str | None = None,
) -> QPushButton:
    btn = QPushButton(emoji, parent)
    btn.setProperty("class", "EmojiIconBtn")
    btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if object_name:
        btn.setObjectName(object_name)
    return btn


class EdgeGlowNub(QFrame):
    """Subtle glowing neon edge indicator for top-center and middle-right hotspots."""

    def __init__(self, orientation: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.orientation = orientation
        self.setObjectName("EdgeGlowNubTop" if orientation == "top" else "EdgeGlowNubRight")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if orientation == "top":
            self.setFixedSize(76, 4)
        else:
            self.setFixedSize(4, 68)


class TopGlassPill(QFrame):
    """Top-center floating glass control pill with compact URL readout and emoji controls."""

    back_requested = Signal()
    forward_requested = Signal()
    reload_requested = Signal()
    spotlight_requested = Signal()
    new_tab_requested = Signal()
    overview_requested = Signal()
    side_pane_requested = Signal()
    shield_requested = Signal()
    web_memory_requested = Signal()
    ai_popover_requested = Signal()
    capture_requested = Signal()
    passthrough_requested = Signal()
    minimize_requested = Signal()
    maximize_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopGlassPill")
        self._drag_origin: QPoint | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        self._brand_label = QLabel(BRAND_DISPLAY, self)
        self._brand_label.setProperty("class", "SectionTitle")
        self._brand_label.setToolTip("Bowser (drag pill to move window)")
        layout.addWidget(self._brand_label)

        self.back_btn = _make_emoji_btn("◀", "Back (Alt+Left)", self)
        self.forward_btn = _make_emoji_btn("▶", "Forward (Alt+Right)", self)
        self.reload_btn = _make_emoji_btn("🔄", "Reload (Ctrl+R)", self)
        self.url_btn = QPushButton("Work · about:blank", self)
        self.url_btn.setObjectName("PillUrlReadout")
        self.url_btn.setToolTip("Open Spotlight URL bar (Ctrl+L)")
        self.url_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.url_btn.setMinimumWidth(220)
        self.url_btn.setMaximumWidth(340)
        self.url_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.new_tab_btn = _make_emoji_btn("➕", "New Tab (Ctrl+T)", self)
        self.overview_btn = _make_emoji_btn("⊞", "Workspaces & Tabs Overview (Alt+O)", self)
        self.side_pane_btn = _make_emoji_btn("📱", "Toggle Right Side-App Pane (Alt+R)", self)
        self.shield_btn = _make_emoji_btn(
            "🛡️",
            "Toggle Read-Only Shield (Ctrl+Alt+R)",
            self,
            object_name="ShieldBtn",
        )
        self.shield_btn.setProperty("shielded", False)
        self.shield_btn.setProperty("blocked", False)
        self.memory_btn = _make_emoji_btn(
            "🧠",
            "Toggle Web Memory Drawer (Ctrl+Alt+M)",
            self,
            object_name="WebMemoryBtn",
        )
        self.ai_btn = _make_emoji_btn(
            "✨",
            "Bowser AI Micro-Skills (Ctrl+Alt+I) — Ollama Offline",
            self,
            object_name="AIBtn",
        )
        self.ai_btn.setProperty("online", False)
        self.capture_btn = _make_emoji_btn(
            "📸",
            "Capture Sanitized Evidence (Ctrl+Alt+S)",
            self,
            object_name="CaptureBtn",
        )
        self.passthrough_btn = _make_emoji_btn(
            "⚡",
            "Toggle Pass-Through Mode (Ctrl+Alt+P)",
            self,
            object_name="PassThroughBtn",
        )
        self.passthrough_btn.setProperty("passthrough", False)

        self.min_btn = _make_emoji_btn("—", "Minimize window", self)
        self.max_btn = _make_emoji_btn("□", "Maximize / Restore window", self)
        self.close_btn = _make_emoji_btn("×", "Close Bowser", self)

        for widget in (
            self.back_btn,
            self.forward_btn,
            self.reload_btn,
            self.url_btn,
            self.new_tab_btn,
            self.overview_btn,
            self.side_pane_btn,
            self.shield_btn,
            self.memory_btn,
            self.ai_btn,
            self.capture_btn,
            self.passthrough_btn,
            self.min_btn,
            self.max_btn,
            self.close_btn,
        ):
            layout.addWidget(widget)

        self.back_btn.clicked.connect(self.back_requested)
        self.forward_btn.clicked.connect(self.forward_requested)
        self.reload_btn.clicked.connect(self.reload_requested)
        self.url_btn.clicked.connect(self.spotlight_requested)
        self.new_tab_btn.clicked.connect(self.new_tab_requested)
        self.overview_btn.clicked.connect(self.overview_requested)
        self.side_pane_btn.clicked.connect(self.side_pane_requested)
        self.shield_btn.clicked.connect(self.shield_requested)
        self.memory_btn.clicked.connect(self.web_memory_requested)
        self.ai_btn.clicked.connect(self.ai_popover_requested)
        self.capture_btn.clicked.connect(self.capture_requested)
        self.passthrough_btn.clicked.connect(self.passthrough_requested)
        self.min_btn.clicked.connect(self.minimize_requested)
        self.max_btn.clicked.connect(self.maximize_requested)
        self.close_btn.clicked.connect(self.close_requested)

        self.adjustSize()

    def set_context(
        self,
        *,
        workspace_name: str,
        url: str,
        passthrough_enabled: bool,
        can_back: bool,
        can_forward: bool,
        shielded: bool = False,
        blocked_count: int = 0,
        ollama_online: bool = False,
    ) -> None:
        """Update compact URL readout and button states."""
        display_url = url if len(url) <= 44 else url[:41] + "..."
        self.url_btn.setText(f"{workspace_name} · {display_url}")
        self.url_btn.setToolTip(f"{url}\nClick or press Ctrl+L to navigate")
        self.back_btn.setEnabled(can_back)
        self.forward_btn.setEnabled(can_forward)

        self.shield_btn.setProperty("shielded", shielded)
        self.shield_btn.setProperty("blocked", shielded and blocked_count > 0)
        self.shield_btn.style().unpolish(self.shield_btn)
        self.shield_btn.style().polish(self.shield_btn)
        if shielded and blocked_count > 0:
            self.shield_btn.setToolTip(
                f"Read-Only Shield ON ({blocked_count} blocked) — Ctrl+Alt+R to unshield"
            )
        elif shielded:
            self.shield_btn.setToolTip("Read-Only Shield ON — Ctrl+Alt+R to unshield")
        else:
            self.shield_btn.setToolTip("Toggle Read-Only Shield (Ctrl+Alt+R)")

        self.ai_btn.setProperty("online", ollama_online)
        self.ai_btn.style().unpolish(self.ai_btn)
        self.ai_btn.style().polish(self.ai_btn)
        self.ai_btn.setToolTip(
            "Bowser AI Micro-Skills (Ctrl+Alt+I) — Ollama Online"
            if ollama_online
            else "Bowser AI Micro-Skills (Ctrl+Alt+I) — Ollama Offline"
        )

        self.passthrough_btn.setProperty("passthrough", passthrough_enabled)
        self.passthrough_btn.style().unpolish(self.passthrough_btn)
        self.passthrough_btn.style().polish(self.passthrough_btn)
        self.passthrough_btn.setToolTip(
            "Pass-Through ON (Ctrl+Alt+P to resume Bowser shortcuts)"
            if passthrough_enabled
            else "Toggle Pass-Through Mode (Ctrl+Alt+P)"
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            if win is not None and not win.isMaximized():
                self._drag_origin = event.globalPosition().toPoint() - win.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_origin is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            win = self.window()
            if win is not None and not win.isMaximized():
                win.move(event.globalPosition().toPoint() - self._drag_origin)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_origin = None
        super().mouseReleaseEvent(event)


class RightSideAppPopover(QFrame):
    """Right-edge floating Side-App icon strip with quick-pin button."""

    side_app_selected = Signal(int)
    pin_current_tab_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RightSideAppPopover")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(8, 10, 8, 10)
        self._layout.setSpacing(6)
        self._app_buttons: dict[int, QPushButton] = {}
        self.pin_btn: QPushButton | None = None
        self.set_side_apps([])

    def set_side_apps(self, side_apps: list[SideApp], active_id: int | None = None) -> None:
        """Rebuild emoji-only buttons for the pinned Side-Apps plus the '+' pin button."""
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._app_buttons.clear()

        for app in side_apps:
            btn = _make_emoji_btn(
                app.icon_emoji,
                f"{app.title} ({app.view_mode})",
                self,
            )
            btn.setProperty("active", app.id == active_id)
            btn.clicked.connect(lambda _checked=False, aid=app.id: self.side_app_selected.emit(aid))
            self._layout.addWidget(btn)
            self._app_buttons[app.id] = btn

        self.pin_btn = _make_emoji_btn(
            "➕",
            "Pin current tab URL as Side-App",
            self,
            object_name="PinSideAppBtn",
        )
        self.pin_btn.clicked.connect(self.pin_current_tab_requested)
        self._layout.addWidget(self.pin_btn)
        self.adjustSize()


class SpotlightUrlBar(QFrame):
    """Centered Ctrl+L Spotlight URL & search overlay."""

    url_submitted = Signal(str)
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SpotlightUrlBar")
        self.setFixedWidth(560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self._title_label = QLabel("Spotlight Navigation", self)
        self._title_label.setProperty("class", "SectionTitle")
        self._hint_label = QLabel("Enter to navigate · Esc to close", self)
        self._hint_label.setProperty("class", "MutedLabel")
        header.addWidget(self._title_label)
        header.addStretch(1)
        header.addWidget(self._hint_label)

        self.input = QLineEdit(self)
        self.input.setObjectName("SpotlightInput")
        self.input.setPlaceholderText("Enter URL or search query...")
        self.input.returnPressed.connect(self._on_submit)

        layout.addLayout(header)
        layout.addWidget(self.input)
        self.adjustSize()

    def open_with_url(self, workspace_name: str, current_url: str) -> None:
        self._title_label.setText(f"{workspace_name} · Spotlight")
        self.input.setText("" if current_url == "about:blank" else current_url)
        self.input.selectAll()
        self.show()
        self.raise_()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _on_submit(self) -> None:
        text = self.input.text().strip()
        self.hide()
        if text:
            self.url_submitted.emit(text)
        else:
            self.dismissed.emit()

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.dismissed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class WorkspaceToast(QFrame):
    """Non-interactive 1-second corner toast shown on workspace switch or mode change."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspaceToast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(8)

        self._dot = QLabel("●", self)
        self._label = QLabel("", self)
        self._label.setProperty("class", "SectionTitle")
        layout.addWidget(self._dot)
        layout.addWidget(self._label)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, accent_hex: str = "#00E5FF", duration_ms: int = 1000) -> None:
        self._dot.setStyleSheet(f"color: {accent_hex}; font-size: 14px;")
        self._label.setText(text)
        self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(duration_ms)


class ShieldBlockedToast(QFrame):
    """Interactive corner toast with burst coalescing and 1-click Shield overrides."""

    allow_once_requested = Signal(str)
    unshield_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ShieldBlockedToast")
        self._counts: dict[str, int] = {}
        self._active_hostname: str = ""
        self._last_method: str = "POST"
        self._pending_dirty: bool = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self._icon = QLabel("🛡️", self)
        self._message = QLabel("", self)
        self._message.setProperty("class", "SectionTitle")

        self.allow_once_btn = QPushButton("Allow Once", self)
        self.allow_once_btn.setProperty("class", "ActionPillBtn")
        self.allow_once_btn.setToolTip("Grant a 1-shot mutating request override for this domain")
        self.allow_once_btn.clicked.connect(self._on_allow_once)

        self.unshield_btn = QPushButton("Unshield", self)
        self.unshield_btn.setProperty("class", "FavoriteChip")
        self.unshield_btn.setToolTip("Disable Read-Only Shield for this domain (Ctrl+Alt+R)")
        self.unshield_btn.clicked.connect(self._on_unshield)

        self.close_btn = _make_emoji_btn("×", "Dismiss notification", self)
        self.close_btn.clicked.connect(self.hide)

        layout.addWidget(self._icon)
        layout.addWidget(self._message)
        layout.addWidget(self.allow_once_btn)
        layout.addWidget(self.unshield_btn)
        layout.addWidget(self.close_btn)

        self._coalesce_timer = QTimer(self)
        self._coalesce_timer.setSingleShot(True)
        self._coalesce_timer.setInterval(150)
        self._coalesce_timer.timeout.connect(self.flush_pending)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(6000)
        self._hide_timer.timeout.connect(self.hide)

    @property
    def active_hostname(self) -> str:
        return self._active_hostname

    def blocked_count_for(self, hostname: str) -> int:
        return self._counts.get(hostname.lower(), 0)

    def reset_counts(self, hostname: str | None = None) -> None:
        if hostname is None:
            self._counts.clear()
        else:
            self._counts.pop(hostname.lower(), None)

    def record_blocked(self, hostname: str, method: str) -> int:
        """Record a blocked mutating request and coalesce rapid SPA burst redraws."""
        host = hostname.strip().lower()
        count = self._counts.get(host, 0) + 1
        self._counts[host] = count
        self._active_hostname = host
        self._last_method = method.upper()

        if not self.isVisible() or not self._coalesce_timer.isActive():
            self._render_current()
            self._coalesce_timer.start()
        else:
            self._pending_dirty = True

        self._hide_timer.start()
        return count

    def flush_pending(self) -> None:
        """Flush any coalesced burst update immediately."""
        if self._pending_dirty and self._active_hostname:
            self._pending_dirty = False
            self._render_current()

    def _render_current(self) -> None:
        count = self._counts.get(self._active_hostname, 1)
        noun = "request" if count == 1 else "requests"
        self._message.setText(
            f"Blocked {count} {self._last_method} {noun} on {self._active_hostname}"
        )
        self.adjustSize()
        self.show()
        self.raise_()

    def _on_allow_once(self) -> None:
        host = self._active_hostname
        self.hide()
        if host:
            self.allow_once_requested.emit(host)

    def _on_unshield(self) -> None:
        host = self._active_hostname
        self.hide()
        if host:
            self.unshield_requested.emit(host)
