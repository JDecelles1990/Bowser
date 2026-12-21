"""Direct-child floating Dark Neon Glass overlays for MainWindow."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src import BRAND_DISPLAY
from src.core.models import Favorite, SideApp
from src.core.viewport import extract_hostname, hostname_monogram, monogram_color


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
    """Subtle glowing neon edge indicator for top, left, right, and bottom hover hotspots."""

    def __init__(self, orientation: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.orientation = orientation
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if orientation == "top":
            self.setObjectName("EdgeGlowNubTop")
            self.setFixedSize(76, 4)
        elif orientation == "left":
            self.setObjectName("EdgeGlowNubLeft")
            self.setFixedSize(3, 44)
        elif orientation == "bottom":
            self.setObjectName("EdgeGlowNubBottom")
            self.setFixedSize(48, 3)
        else:
            self.setObjectName("EdgeGlowNubRight")
            self.setFixedSize(4, 68)


class TopWindowDragBar(QFrame):
    """Slim top drag bar so the frameless window moves even when TopGlassPill is hidden."""

    double_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopWindowDragBar")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Drag to move window · Double-click to maximize")
        self._drag_origin: QPoint | None = None
        self._press_global: QPoint | None = None
        self._system_move_started: bool = False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            if win is not None and not win.isMaximized():
                gpos = event.globalPosition().toPoint()
                self._press_global = gpos
                self._drag_origin = gpos - win.frameGeometry().topLeft()
                self._system_move_started = False
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._drag_origin is not None
            and self._press_global is not None
            and not self._system_move_started
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            win = self.window()
            if win is not None and not win.isMaximized():
                gpos = event.globalPosition().toPoint()
                dist = (gpos - self._press_global).manhattanLength()
                if dist >= max(1, QApplication.startDragDistance()):
                    handle = win.windowHandle()
                    if (
                        sys.platform == "win32"
                        and handle is not None
                        and handle.startSystemMove()
                    ):
                        self._system_move_started = True
                        self._drag_origin = None
                        self._press_global = None
                        event.accept()
                        return
                    win.move(gpos - self._drag_origin)
                    event.accept()
                    return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_origin = None
        self._press_global = None
        self._system_move_started = False
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = None
            self._press_global = None
            self._system_move_started = False
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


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
    adblock_requested = Signal()
    web_memory_requested = Signal()
    ai_popover_requested = Signal()
    capture_requested = Signal()
    downloads_requested = Signal()
    passthrough_requested = Signal()
    settings_requested = Signal()
    bubble_requested = Signal()
    opacity_changed = Signal(int)
    opacity_committed = Signal(int)
    opacity_drag_started = Signal()
    opacity_drag_finished = Signal()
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
        self.adblock_btn = _make_emoji_btn(
            "🚫",
            "Built-In Ad-Blocker ON — click to pause on this site",
            self,
            object_name="AdBlockBtn",
        )
        self.adblock_btn.setProperty("enabled", True)
        self.adblock_btn.setProperty("bypassed", False)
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
        self.downloads_btn = _make_emoji_btn(
            "📥",
            "Downloads (Ctrl+J)",
            self,
            object_name="DownloadsBtn",
        )
        self.downloads_btn.setProperty("downloading", False)
        self.passthrough_btn = _make_emoji_btn(
            "⚡",
            "Toggle Pass-Through Mode (Ctrl+Alt+P)",
            self,
            object_name="PassThroughBtn",
        )
        self.passthrough_btn.setProperty("passthrough", False)
        self.settings_btn = _make_emoji_btn(
            "⚙️",
            "Settings (Ctrl+,)",
            self,
            object_name="SettingsBtn",
        )
        self.bubble_btn = _make_emoji_btn(
            "🫧",
            "Bubble Mode requires a single tab in this window",
            self,
            object_name="BubbleModeBtn",
        )
        self.bubble_btn.setEnabled(False)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.opacity_slider.setObjectName("TopOpacitySlider")
        self.opacity_slider.setRange(50, 100)
        self.opacity_slider.setSingleStep(5)
        self.opacity_slider.setPageStep(10)
        self.opacity_slider.setValue(100)
        self.opacity_slider.setFixedWidth(68)
        self.opacity_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.opacity_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.opacity_slider.setToolTip("Window Opacity: 100% (50%–100%)")
        self.opacity_slider.valueChanged.connect(self._on_opacity_value_changed)
        self.opacity_slider.sliderPressed.connect(self.opacity_drag_started)
        self.opacity_slider.sliderReleased.connect(self._on_opacity_slider_released)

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
            self.adblock_btn,
            self.memory_btn,
            self.ai_btn,
            self.capture_btn,
            self.downloads_btn,
            self.passthrough_btn,
            self.settings_btn,
            self.bubble_btn,
            self.opacity_slider,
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
        self.adblock_btn.clicked.connect(self.adblock_requested)
        self.memory_btn.clicked.connect(self.web_memory_requested)
        self.ai_btn.clicked.connect(self.ai_popover_requested)
        self.capture_btn.clicked.connect(self.capture_requested)
        self.downloads_btn.clicked.connect(self.downloads_requested)
        self.passthrough_btn.clicked.connect(self.passthrough_requested)
        self.settings_btn.clicked.connect(self.settings_requested)
        self.bubble_btn.clicked.connect(self.bubble_requested)
        self.min_btn.clicked.connect(self.minimize_requested)
        self.max_btn.clicked.connect(self.maximize_requested)
        self.close_btn.clicked.connect(self.close_requested)

        self.adjustSize()

    def set_bubble_available(self, enabled: bool) -> None:
        """Enable Bubble Mode button strictly when this window owns exactly 1 tab."""
        allowed = bool(enabled)
        self.bubble_btn.setEnabled(allowed)
        self.bubble_btn.setToolTip(
            "Collapse window to Floating Bubble (Alt+B)"
            if allowed
            else "Bubble Mode requires a single tab in this window"
        )

    def set_opacity_percent(self, percent: int) -> None:
        """Sync slider value and tooltip to `percent` (clamped 50–100) without re-emitting."""
        clamped = max(50, min(100, int(percent)))
        self.opacity_slider.blockSignals(True)
        self.opacity_slider.setValue(clamped)
        self.opacity_slider.blockSignals(False)
        self.opacity_slider.setToolTip(f"Window Opacity: {clamped}% (50%–100%)")

    def _on_opacity_value_changed(self, value: int) -> None:
        clamped = max(50, min(100, int(value)))
        self.opacity_slider.setToolTip(f"Window Opacity: {clamped}% (50%–100%)")
        self.opacity_changed.emit(clamped)
        if not self.opacity_slider.isSliderDown():
            self.opacity_committed.emit(clamped)

    def _on_opacity_slider_released(self) -> None:
        self.opacity_committed.emit(max(50, min(100, int(self.opacity_slider.value()))))
        self.opacity_drag_finished.emit()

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
        adblock_enabled: bool = True,
        adblock_bypassed: bool = False,
        adblock_count: int = 0,
        ollama_online: bool = False,
        active_downloads: int = 0,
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

        self.adblock_btn.setProperty("enabled", bool(adblock_enabled and not adblock_bypassed))
        self.adblock_btn.setProperty("bypassed", bool(adblock_bypassed))
        self.adblock_btn.style().unpolish(self.adblock_btn)
        self.adblock_btn.style().polish(self.adblock_btn)
        if not adblock_enabled:
            self.adblock_btn.setToolTip("Ad-Blocker OFF globally (enable in Settings)")
        elif adblock_bypassed:
            self.adblock_btn.setToolTip("Ad-Blocker PAUSED on this site — click to resume")
        elif adblock_count > 0:
            self.adblock_btn.setToolTip(
                f"Ad-Blocker ON ({adblock_count} blocked) — click to pause on this site"
            )
        else:
            self.adblock_btn.setToolTip("Ad-Blocker ON — click to pause on this site")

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

        downloading = active_downloads > 0
        self.downloads_btn.setProperty("downloading", downloading)
        self.downloads_btn.style().unpolish(self.downloads_btn)
        self.downloads_btn.style().polish(self.downloads_btn)
        self.downloads_btn.setToolTip(
            f"Downloads ({active_downloads} active) — Ctrl+J"
            if downloading
            else "Downloads (Ctrl+J)"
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
    """Right-edge floating Side-App icon rail with real favicons, monograms, and quick-pin."""

    side_app_selected = Signal(int)
    unpin_side_app_requested = Signal(int)
    copy_side_app_url_requested = Signal(str)
    context_menu_opened = Signal()
    context_menu_closed = Signal()
    pin_current_tab_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RightSideAppPopover")
        self.setFixedWidth(56)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(8, 10, 8, 10)
        self._layout.setSpacing(6)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._app_buttons: dict[int, QPushButton] = {}
        self.pin_btn: QPushButton | None = None
        self.set_side_apps([])

    def button_for(self, side_app_id: int) -> QPushButton | None:
        """Return the rail button widget for `side_app_id`, if present."""
        return self._app_buttons.get(side_app_id)

    def build_item_context_menu(self, app: SideApp, parent: QWidget) -> QMenu:
        """Build the Dark Neon Glass right-click menu for a saved Side-App rail icon."""
        menu = QMenu(parent)
        menu.setObjectName("SideAppContextMenu")
        open_act = menu.addAction("↗ Open in Side Panel")
        copy_act = menu.addAction("📋 Copy URL")
        menu.addSeparator()
        delete_act = menu.addAction("🗑️ Delete Saved Website")
        open_act.triggered.connect(lambda _c=False, aid=app.id: self.side_app_selected.emit(aid))
        copy_act.triggered.connect(
            lambda _c=False, u=app.url: self.copy_side_app_url_requested.emit(u)
        )
        delete_act.triggered.connect(
            lambda _c=False, aid=app.id: self.unpin_side_app_requested.emit(aid)
        )
        return menu

    def _show_item_context_menu(self, app: SideApp, btn: QPushButton, pos: QPoint) -> None:
        menu = self.build_item_context_menu(app, btn)
        self.context_menu_opened.emit()
        try:
            menu.exec(btn.mapToGlobal(pos))
        finally:
            self.context_menu_closed.emit()
            menu.deleteLater()

    def set_side_apps(self, side_apps: list[SideApp], active_id: int | None = None) -> None:
        """Rebuild favicon/monogram buttons for pinned Side-Apps plus the '+' pin button."""
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._app_buttons.clear()

        for app in side_apps:
            btn = QPushButton(self)
            btn.setObjectName("SideAppRailBtn")
            btn.setFixedSize(36, 36)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("active", app.id == active_id)
            btn.setToolTip(f"{app.title} — {app.url}")
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

            pixmap: QPixmap | None = None
            if app.favicon_path:
                fpath = Path(app.favicon_path)
                if fpath.is_file():
                    loaded = QPixmap(str(fpath))
                    if not loaded.isNull():
                        pixmap = loaded

            if pixmap is not None:
                scaled = pixmap.scaled(
                    22,
                    22,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                btn.setIcon(QIcon(scaled))
                btn.setIconSize(QSize(22, 22))
                btn.setText("")
            elif app.icon_emoji and app.icon_emoji.strip() and app.icon_emoji.strip() != "📌":
                btn.setText(app.icon_emoji.strip())
            else:
                monogram = hostname_monogram(app.url, app.title, max_chars=2)
                seed = extract_hostname(app.url) or app.title
                btn.setText(monogram)
                btn.setStyleSheet(
                    f"QPushButton#SideAppRailBtn {{ color: {monogram_color(seed)}; font-size: 12px; font-weight: 700; }}"
                )

            btn.clicked.connect(lambda _checked=False, aid=app.id: self.side_app_selected.emit(aid))
            btn.customContextMenuRequested.connect(
                lambda pos, sa=app, b=btn: self._show_item_context_menu(sa, b, pos)
            )
            self._layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignHCenter)
            self._app_buttons[app.id] = btn

        self.pin_btn = _make_emoji_btn(
            "➕",
            "Pin current tab URL to Right Sidebar Rail",
            self,
            object_name="PinSideAppBtn",
        )
        self.pin_btn.clicked.connect(self.pin_current_tab_requested)
        self._layout.addWidget(self.pin_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.adjustSize()


class _FavoriteTileBtn(QPushButton):
    """Compact icon tile rendered inside SpotlightUrlBar's pinned favorites strip."""

    open_requested = Signal(str)
    open_new_tab_requested = Signal(str)
    copy_url_requested = Signal(str)
    toggle_scope_requested = Signal(int)
    unpin_requested = Signal(int)

    def __init__(
        self,
        favorite: Favorite,
        workspace_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.favorite = favorite
        self._workspace_name = workspace_name or "Workspace"
        self._ctrl_press = False

        self.setObjectName("SpotlightFavTile")
        self.setFixedSize(36, 36)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setProperty("scope", "global" if favorite.workspace_id is None else "workspace")
        self.setToolTip(
            f"{favorite.title} — {favorite.url}\n"
            "Click: open · Middle/Ctrl+Click: new tab · Right-click: options"
        )
        self._apply_icon()
        self.clicked.connect(self._on_clicked)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def _apply_icon(self) -> None:
        pixmap: QPixmap | None = None
        if self.favorite.favicon_path:
            fpath = Path(self.favorite.favicon_path)
            if fpath.is_file():
                loaded = QPixmap(str(fpath))
                if not loaded.isNull():
                    pixmap = loaded

        if pixmap is not None:
            scaled = pixmap.scaled(
                22,
                22,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.setIcon(QIcon(scaled))
            self.setIconSize(QSize(22, 22))
            self.setText("")
        elif (
            self.favorite.icon_emoji
            and self.favorite.icon_emoji.strip()
            and self.favorite.icon_emoji.strip() != "📌"
        ):
            self.setText(self.favorite.icon_emoji.strip())
        else:
            monogram = hostname_monogram(self.favorite.url, self.favorite.title, max_chars=2)
            seed = extract_hostname(self.favorite.url) or self.favorite.title
            self.setText(monogram)
            self.setStyleSheet(
                f"QPushButton#SpotlightFavTile {{ color: {monogram_color(seed)}; font-size: 12px; font-weight: 700; }}"
            )

    def _on_clicked(self) -> None:
        mods = QApplication.keyboardModifiers()
        if self._ctrl_press or (mods & Qt.KeyboardModifier.ControlModifier):
            self._ctrl_press = False
            self.open_new_tab_requested.emit(self.favorite.url)
        else:
            self.open_requested.emit(self.favorite.url)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self.open_new_tab_requested.emit(self.favorite.url)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._ctrl_press = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        super().mousePressEvent(event)

    def build_context_menu(self, parent: QWidget | None = None) -> QMenu:
        menu = QMenu(parent or self)
        menu.setObjectName("FavoriteContextMenu")
        copy_act = menu.addAction("📋 Copy URL")
        scope_label = (
            f"Move to {self._workspace_name}"
            if self.favorite.workspace_id is None
            else "Move to Global"
        )
        scope_action = menu.addAction(scope_label)
        menu.addSeparator()
        delete_action = menu.addAction("🗑️ Delete Saved Website")
        copy_act.triggered.connect(
            lambda _c=False, u=self.favorite.url: self.copy_url_requested.emit(u)
        )
        scope_action.triggered.connect(
            lambda _c=False, fid=self.favorite.id: self.toggle_scope_requested.emit(fid)
        )
        delete_action.triggered.connect(
            lambda _c=False, fid=self.favorite.id: self.unpin_requested.emit(fid)
        )
        return menu

    def _show_context_menu(self, pos: QPoint) -> None:
        menu = self.build_context_menu(self)
        menu.exec(self.mapToGlobal(pos))
        menu.deleteLater()


class SpotlightUrlBar(QFrame):
    """Centered Ctrl+L Spotlight URL & search overlay with pinned favorites icon strip."""

    url_submitted = Signal(str)
    dismissed = Signal()
    favorite_clicked = Signal(str)
    favorite_open_new_tab = Signal(str)
    favorite_copy_url_requested = Signal(str)
    favorite_toggle_scope_requested = Signal(int)
    favorite_unpin_requested = Signal(int)
    pin_current_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SpotlightUrlBar")
        self.setFixedWidth(560)
        self._fav_tiles: dict[int, _FavoriteTileBtn] = {}
        self.pin_fav_btn: QPushButton | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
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

        self._favorites_strip = QScrollArea(self)
        self._favorites_strip.setObjectName("SpotlightFavoritesStrip")
        self._favorites_strip.setWidgetResizable(True)
        self._favorites_strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._favorites_strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._favorites_strip.setFixedHeight(46)
        self._favorites_strip.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._fav_host = QWidget(self._favorites_strip)
        self._fav_host.setObjectName("SpotlightFavoritesHost")
        self._fav_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._fav_layout = QHBoxLayout(self._fav_host)
        self._fav_layout.setContentsMargins(0, 4, 0, 4)
        self._fav_layout.setSpacing(6)
        self._fav_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._favorites_strip.setWidget(self._fav_host)

        layout.addLayout(header)
        layout.addWidget(self.input)
        layout.addWidget(self._favorites_strip)

        self.set_favorites("Workspace", [], [])
        self.adjustSize()

    @property
    def favorite_tile_ids(self) -> list[int]:
        return list(self._fav_tiles.keys())

    def favorite_tile(self, favorite_id: int) -> QPushButton | None:
        return self._fav_tiles.get(favorite_id)

    def set_favorites(
        self,
        workspace_name: str,
        workspace_favorites: list[Favorite],
        global_favorites: list[Favorite],
    ) -> None:
        """Rebuild the always-visible pinned favorites icon strip."""
        while self._fav_layout.count():
            item = self._fav_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._fav_tiles.clear()

        ws_label = (workspace_name or "Workspace").strip()

        def _append_tile(fav: Favorite) -> None:
            tile = _FavoriteTileBtn(fav, ws_label, self._fav_host)
            tile.open_requested.connect(self._on_favorite_open)
            tile.open_new_tab_requested.connect(self._on_favorite_open_new_tab)
            tile.copy_url_requested.connect(self.favorite_copy_url_requested)
            tile.toggle_scope_requested.connect(self.favorite_toggle_scope_requested)
            tile.unpin_requested.connect(self.favorite_unpin_requested)
            self._fav_layout.addWidget(tile)
            self._fav_tiles[fav.id] = tile

        for fav in workspace_favorites:
            _append_tile(fav)

        if workspace_favorites and global_favorites:
            divider = QFrame(self._fav_host)
            divider.setObjectName("SpotlightFavDivider")
            divider.setFixedSize(1, 22)
            self._fav_layout.addWidget(divider)

        for fav in global_favorites:
            _append_tile(fav)

        self.pin_fav_btn = _make_emoji_btn(
            "➕",
            f"Pin current website to {ws_label}",
            self._fav_host,
            object_name="SpotlightPinFavBtn",
        )
        self.pin_fav_btn.clicked.connect(self.pin_current_requested)
        self._fav_layout.addWidget(self.pin_fav_btn)
        self._fav_layout.addStretch(1)
        self.adjustSize()

    def _on_favorite_open(self, url: str) -> None:
        self.hide()
        self.favorite_clicked.emit(url)

    def _on_favorite_open_new_tab(self, url: str) -> None:
        self.hide()
        self.favorite_open_new_tab.emit(url)

    def open_with_url(
        self,
        workspace_name: str,
        current_url: str,
        *,
        select_all: bool = True,
    ) -> None:
        self._title_label.setText(f"{workspace_name} · Spotlight")
        text = "" if (not current_url or current_url.strip().lower() == "about:blank") else current_url
        self.input.setText(text)
        self.show()
        self.raise_()
        self.focus_input(select_all=select_all)

    def focus_input(self, *, select_all: bool = True) -> None:
        """Focus the URL line edit, either selecting all text or placing the caret at the end."""
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if select_all:
            self.input.selectAll()
        else:
            self.input.deselect()
            self.input.setCursorPosition(len(self.input.text()))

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


class FindInPageBar(QFrame):
    """Floating Dark Neon Glass Ctrl+F find-in-page overlay (zero reflow)."""

    find_requested = Signal(str, bool)
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FindInPageBar")
        self.setFixedWidth(340)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 8, 6)
        layout.setSpacing(6)

        self.input = QLineEdit(self)
        self.input.setObjectName("FindBarInput")
        self.input.setPlaceholderText("Find in page...")
        self.input.textChanged.connect(lambda txt: self.find_requested.emit(txt, False))
        self.input.returnPressed.connect(self._on_next)

        self.prev_btn = _make_emoji_btn(
            "▲",
            "Previous match (Shift+F3)",
            self,
            object_name="FindPrevBtn",
        )
        self.next_btn = _make_emoji_btn(
            "▼",
            "Next match (F3)",
            self,
            object_name="FindNextBtn",
        )
        self.close_btn = _make_emoji_btn(
            "×",
            "Close find bar (Esc)",
            self,
            object_name="FindCloseBtn",
        )

        self.prev_btn.clicked.connect(self._on_prev)
        self.next_btn.clicked.connect(self._on_next)
        self.close_btn.clicked.connect(self.dismiss)

        layout.addWidget(self.input, stretch=1)
        layout.addWidget(self.prev_btn)
        layout.addWidget(self.next_btn)
        layout.addWidget(self.close_btn)
        self.adjustSize()

    def open_find(self, initial_text: str | None = None) -> None:
        if initial_text is not None:
            self.input.setText(initial_text)
        self.show()
        self.raise_()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.input.selectAll()

    def dismiss(self) -> None:
        self.hide()
        self.closed.emit()

    def _on_next(self) -> None:
        self.find_requested.emit(self.input.text(), False)

    def _on_prev(self) -> None:
        self.find_requested.emit(self.input.text(), True)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self._on_prev()
            event.accept()
            return
        super().keyPressEvent(event)


class SelectionQuickPill(QFrame):
    """Compact floating Dark Neon Glass pill shown on non-editable text selection release."""

    explain_requested = Signal(str, object)
    translate_requested = Signal(str, object)
    explain_and_translate_requested = Signal(str, object)
    search_google_requested = Signal(str)
    read_aloud_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SelectionQuickPill")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._selected_text: str = ""
        self._anchor_global: tuple[int, int] | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        self.explain_btn = _make_emoji_btn(
            "💡",
            "Explain Selection (Ollama)",
            self,
            object_name="SelectionPillExplainBtn",
        )
        self.translate_btn = _make_emoji_btn(
            "🌐",
            "Translate EN ⇄ FR (Ollama)",
            self,
            object_name="SelectionPillTranslateBtn",
        )
        self.both_btn = _make_emoji_btn(
            "✨",
            "Explain & Translate (Ollama)",
            self,
            object_name="SelectionPillBothBtn",
        )
        self.search_btn = _make_emoji_btn(
            "🔍",
            "Search Google in Side Panel (Ctrl+Alt+G)",
            self,
            object_name="SelectionPillSearchBtn",
        )
        self.read_aloud_btn = _make_emoji_btn(
            "🔊",
            "Read Aloud in TTS/STT (Ctrl+Alt+T)",
            self,
            object_name="SelectionPillReadAloudBtn",
        )

        for btn in (
            self.explain_btn,
            self.translate_btn,
            self.both_btn,
            self.search_btn,
            self.read_aloud_btn,
        ):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            layout.addWidget(btn)

        self.explain_btn.clicked.connect(self._on_explain)
        self.translate_btn.clicked.connect(self._on_translate)
        self.both_btn.clicked.connect(self._on_both)
        self.search_btn.clicked.connect(self._on_search)
        self.read_aloud_btn.clicked.connect(self._on_read_aloud)
        self.adjustSize()

    @property
    def selected_text(self) -> str:
        return self._selected_text

    @property
    def anchor_global_pos(self) -> tuple[int, int] | None:
        return self._anchor_global

    def show_for(
        self,
        selected_text: str,
        anchor_local: QPoint,
        anchor_global: tuple[int, int],
        bounds: QRect,
    ) -> None:
        """Position slightly above/beside the selection release point, clamped inside `bounds`."""
        self._selected_text = selected_text
        self._anchor_global = anchor_global
        self.adjustSize()
        pw = self.width()
        ph = self.height()

        desired_x = anchor_local.x() - (pw // 2)
        desired_y = anchor_local.y() - ph - 12
        if desired_y < bounds.top():
            desired_y = anchor_local.y() + 14

        max_x = max(bounds.left(), bounds.right() - pw + 1)
        max_y = max(bounds.top(), bounds.bottom() - ph + 1)
        clamped_x = min(max(desired_x, bounds.left()), max_x)
        clamped_y = min(max(desired_y, bounds.top()), max_y)
        self.move(clamped_x, clamped_y)
        self.show()
        self.raise_()

    def _on_explain(self) -> None:
        txt, anc = self._selected_text, self._anchor_global
        self.hide()
        if txt:
            self.explain_requested.emit(txt, anc)

    def _on_translate(self) -> None:
        txt, anc = self._selected_text, self._anchor_global
        self.hide()
        if txt:
            self.translate_requested.emit(txt, anc)

    def _on_both(self) -> None:
        txt, anc = self._selected_text, self._anchor_global
        self.hide()
        if txt:
            self.explain_and_translate_requested.emit(txt, anc)

    def _on_search(self) -> None:
        txt = self._selected_text
        self.hide()
        if txt:
            self.search_google_requested.emit(txt)

    def _on_read_aloud(self) -> None:
        txt = self._selected_text
        self.hide()
        if txt:
            self.read_aloud_requested.emit(txt)
