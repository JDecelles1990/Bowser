"""Direct-child Neon Glass Left Tab Rail with drag/detach/reattach support."""

from __future__ import annotations

import zlib
from collections.abc import Callable

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QCursor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QEnterEvent,
    QIcon,
    QMouseEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.core.detach_bubble import (
    BOWSER_TAB_MIME,
    DetachedTabTransferPayload,
    can_detach_tab,
    can_enter_bubble_mode,
    can_reattach_to_workspace,
    compute_drop_insert_index,
)
from src.core.models import Tab
from src.core.viewport import extract_hostname
from src.ui.overlays import _make_emoji_btn
from src.ui.tab_preview_card import (
    PREVIEW_THUMB_HEIGHT,
    PREVIEW_THUMB_WIDTH,
    TabPreviewCard,
    _load_pixmap,
)

__all__ = [
    "LeftTabRail",
    "PREVIEW_THUMB_HEIGHT",
    "PREVIEW_THUMB_WIDTH",
    "TabPreviewCard",
    "_load_pixmap",
    "monogram_color",
    "monogram_for",
]

_NEON_MONOGRAM_PALETTE = (
    "#00E5FF",
    "#A855F7",
    "#22C55E",
    "#F59E0B",
    "#EC4899",
    "#38BDF8",
    "#FB7185",
    "#34D399",
)


def monogram_for(url: str, title: str) -> str:
    """Return a single uppercase monogram character derived from host or title."""
    host = extract_hostname(url)
    if host.startswith("www."):
        host = host[4:]
    for source in (host, title or ""):
        for ch in source:
            if ch.isalnum():
                return ch.upper()
    return "🌐"


def monogram_color(seed: str) -> str:
    """Return a deterministic neon accent color for a tab monogram seed."""
    key = (seed or "bowser").encode("utf-8", errors="ignore")
    idx = zlib.crc32(key) % len(_NEON_MONOGRAM_PALETTE)
    return _NEON_MONOGRAM_PALETTE[idx]


class _TabTile(QPushButton):
    """Compact 40x40 icon tile representing an open tab inside LeftTabRail."""

    left_clicked = Signal(int)
    middle_clicked = Signal(int)
    hovered = Signal(int)
    unhovered = Signal(int)
    detach_requested = Signal(int)
    mute_requested = Signal(int)
    copy_url_requested = Signal(str)
    close_requested = Signal(int)
    drag_started = Signal(int, object)
    drag_moved = Signal(int, object)
    drag_finished = Signal(int, object)
    context_menu_opened = Signal()
    context_menu_closed = Signal()

    def __init__(
        self,
        tab: Tab,
        *,
        is_active: bool,
        is_audible: bool = False,
        is_muted: bool = False,
        can_detach: bool = True,
        payload_factory: Callable[[int], DetachedTabTransferPayload | None] | None = None,
        favicon_bytes: bytes | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tab = tab
        self.tab_id = tab.id
        self._can_detach = bool(can_detach)
        self._is_muted = bool(is_muted)
        self._payload_factory = payload_factory
        self._press_pos: QPoint | None = None
        self._dragging: bool = False

        self.setObjectName("TabTile")
        self.setFixedSize(40, 40)
        self.setProperty("active", is_active)
        self.setToolTip(tab.title or tab.url or "Tab")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        pixmap = _load_pixmap(favicon_bytes)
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
        else:
            glyph = monogram_for(tab.url, tab.title)
            self.setText(glyph)
            seed = extract_hostname(tab.url) or tab.title
            self.setStyleSheet(f"QPushButton#TabTile {{ color: {monogram_color(seed)}; }}")

        self.audio_badge = QLabel("", self)
        self.audio_badge.setObjectName("TabTileAudioBadge")
        self.audio_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.audio_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.audio_badge.setFixedSize(16, 16)
        self.audio_badge.move(23, 1)
        if is_muted:
            self.audio_badge.setText("🔇")
            self.audio_badge.setProperty("muted", True)
            self.audio_badge.show()
        elif is_audible:
            self.audio_badge.setText("🔊")
            self.audio_badge.setProperty("audible", True)
            self.audio_badge.show()
        else:
            self.audio_badge.hide()

    def build_context_menu(self, parent: QWidget | None = None) -> QMenu:
        menu = QMenu(parent or self)
        menu.setObjectName("BowserContextMenu")
        detach_act = menu.addAction("↗ Detach Tab to New Window")
        detach_act.setEnabled(self._can_detach)
        if not self._can_detach:
            detach_act.setToolTip("Single-tab window — use Bubble Mode (Alt+B)")
        mute_label = "🔇 Unmute Tab" if self._is_muted else "🔊 Mute Tab"
        mute_act = menu.addAction(mute_label)
        copy_act = menu.addAction("📋 Copy URL")
        menu.addSeparator()
        close_act = menu.addAction("× Close Tab")

        detach_act.triggered.connect(lambda _c=False: self.detach_requested.emit(self.tab_id))
        mute_act.triggered.connect(lambda _c=False: self.mute_requested.emit(self.tab_id))
        copy_act.triggered.connect(
            lambda _c=False: self.copy_url_requested.emit(self.tab.url or "about:blank")
        )
        close_act.triggered.connect(lambda _c=False: self.close_requested.emit(self.tab_id))
        return menu

    def _show_context_menu(self, pos: QPoint) -> None:
        menu = self.build_context_menu(self)
        self.context_menu_opened.emit()
        try:
            menu.exec(self.mapToGlobal(pos))
        finally:
            menu.deleteLater()
            self.context_menu_closed.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._press_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            gpos = event.globalPosition().toPoint()
            if not self._dragging:
                dist = (event.position().toPoint() - self._press_pos).manhattanLength()
                if dist >= max(6, QApplication.startDragDistance()):
                    self._dragging = True
                    self.drag_started.emit(self.tab_id, gpos)
                    event.accept()
                    return
            else:
                self.drag_moved.emit(self.tab_id, gpos)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        was_dragging = self._dragging
        self._press_pos = None
        self._dragging = False
        if event.button() == Qt.MouseButton.MiddleButton:
            self.middle_clicked.emit(self.tab_id)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if was_dragging:
                gpos = event.globalPosition().toPoint()
                self.drag_finished.emit(self.tab_id, gpos)
            elif self.rect().contains(event.position().toPoint()):
                self.left_clicked.emit(self.tab_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def enterEvent(self, event: QEnterEvent) -> None:
        self.hovered.emit(self.tab_id)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self.unhovered.emit(self.tab_id)
        super().leaveEvent(event)


class LeftTabRail(QFrame):
    """Floating middle-left neon glass rail displaying open tabs owned by a window."""

    tab_activated = Signal(int)
    tab_close_requested = Signal(int)
    tab_hovered = Signal(int)
    tab_unhovered = Signal(int)
    tab_detach_requested = Signal(int)
    tab_mute_requested = Signal(int)
    tab_copy_url_requested = Signal(str)
    tab_drag_started = Signal(int, object)
    tab_drag_moved = Signal(int, object)
    tab_drag_finished = Signal(int, object)
    tab_drop_requested = Signal(object, int)
    incompatible_drop_rejected = Signal(str)
    bubble_mode_requested = Signal()
    context_menu_opened = Signal()
    context_menu_closed = Signal()
    new_tab_requested = Signal()
    overview_requested = Signal()

    def __init__(self, parent: QWidget | None = None, *, window_id: str = "main") -> None:
        super().__init__(parent)
        self.window_id = window_id
        self.setObjectName("LeftTabRail")
        self.setFixedWidth(60)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setProperty("dragTarget", False)
        self._tiles: dict[int, _TabTile] = {}
        self._tile_order: list[int] = []
        self._workspace_is_ephemeral: bool = False
        self._payload_factory: Callable[[int], DetachedTabTransferPayload | None] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 10, 8, 10)
        root.setSpacing(6)
        root.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll_area.viewport().setStyleSheet("background: transparent;")

        self._tiles_host = QWidget(self.scroll_area)
        self._tiles_host.setStyleSheet("background: transparent;")
        self._tiles_layout = QVBoxLayout(self._tiles_host)
        self._tiles_layout.setContentsMargins(0, 0, 0, 0)
        self._tiles_layout.setSpacing(6)
        self._tiles_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.scroll_area.setWidget(self._tiles_host)
        root.addWidget(self.scroll_area, stretch=1)

        self.new_tab_btn = _make_emoji_btn("➕", "New tab (Ctrl+T)", self, object_name="RailNewTabBtn")
        self.new_tab_btn.clicked.connect(self.new_tab_requested)
        self.overview_btn = _make_emoji_btn(
            "⊞",
            "Workspaces Overview (Alt+O)",
            self,
            object_name="RailOverviewBtn",
        )
        self.overview_btn.clicked.connect(self.overview_requested)
        self.bubble_btn = _make_emoji_btn(
            "🫧",
            "Bubble Mode requires a single tab in this window",
            self,
            object_name="RailBubbleBtn",
        )
        self.bubble_btn.setEnabled(False)
        self.bubble_btn.clicked.connect(self.bubble_mode_requested)

        root.addWidget(self.new_tab_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        root.addWidget(self.overview_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        root.addWidget(self.bubble_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        self._drop_indicator = QFrame(self)
        self._drop_indicator.setObjectName("LeftTabDropIndicator")
        self._drop_indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._drop_indicator.setFixedHeight(2)
        self._drop_indicator.hide()

    @property
    def tile_ids(self) -> list[int]:
        """Return ordered tab IDs currently rendered in the rail."""
        return list(self._tile_order)

    def tile(self, tab_id: int) -> _TabTile | None:
        """Return the tile button for `tab_id`, if present."""
        return self._tiles.get(tab_id)

    def tile_rect_in(self, target_widget: QWidget, tab_id: int) -> QRect | None:
        """Return the tile rect mapped into `target_widget` coordinates."""
        t = self._tiles.get(tab_id)
        if t is None:
            return None
        origin = t.mapTo(target_widget, QPoint(0, 0))
        return QRect(origin, t.size())

    def tile_centers_y_in(self, target_widget: QWidget) -> list[int]:
        """Return vertical centers of all rendered tiles mapped into `target_widget`."""
        centers: list[int] = []
        for tid in self._tile_order:
            t = self._tiles.get(tid)
            if t is not None:
                top_left = t.mapTo(target_widget, QPoint(0, 0))
                centers.append(top_left.y() + t.height() // 2)
        return centers

    def tile_centers_y_in_global(self) -> list[int]:
        """Return vertical centers of all rendered tiles in global screen coordinates."""
        centers: list[int] = []
        for tid in self._tile_order:
            t = self._tiles.get(tid)
            if t is not None:
                top_left = t.mapToGlobal(QPoint(0, 0))
                centers.append(top_left.y() + t.height() // 2)
        return centers

    def set_drag_target_highlight(self, active: bool) -> None:
        """Toggle glowing neon drop-target border while another window drags a tab."""
        self.setProperty("dragTarget", bool(active))
        if not active:
            self._drop_indicator.hide()
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)

    def update_external_drop_preview(self, global_pos: QPoint | None) -> None:
        """Show/move the 2px neon drop indicator while a mouse-grab tab or bubble drag hovers."""
        if global_pos is None or not self.isVisible():
            self._drop_indicator.hide()
            return
        rail_global = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
        if not rail_global.contains(global_pos):
            self._drop_indicator.hide()
            return
        idx = compute_drop_insert_index(global_pos.y(), self.tile_centers_y_in_global())
        self._position_drop_indicator(idx)

    def set_tabs(
        self,
        tabs: list[Tab],
        active_tab_id: int | None,
        favicon_provider: Callable[[int], bytes | None] | None = None,
        audio_state_provider: Callable[[int], tuple[bool, bool]] | None = None,
        *,
        is_ephemeral: bool = False,
        can_detach: bool | None = None,
        payload_factory: Callable[[int], DetachedTabTransferPayload | None] | None = None,
    ) -> None:
        """Rebuild tab icon tiles for this window's active workspace."""
        self._workspace_is_ephemeral = bool(is_ephemeral)
        if payload_factory is not None:
            self._payload_factory = payload_factory

        while self._tiles_layout.count():
            item = self._tiles_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        self._tiles.clear()
        self._tile_order.clear()

        detach_allowed = can_detach_tab(len(tabs)) if can_detach is None else bool(can_detach)
        bubble_allowed = can_enter_bubble_mode(len(tabs))
        self.bubble_btn.setEnabled(bubble_allowed)
        self.bubble_btn.setToolTip(
            "Collapse window to Floating Bubble (Alt+B)"
            if bubble_allowed
            else "Bubble Mode requires a single tab in this window"
        )

        for tab in tabs:
            icon_bytes = favicon_provider(tab.id) if favicon_provider is not None else None
            is_audible, is_muted = (
                audio_state_provider(tab.id) if audio_state_provider is not None else (False, False)
            )
            is_active = (tab.id == active_tab_id) if active_tab_id is not None else tab.is_active
            tile = _TabTile(
                tab,
                is_active=is_active,
                is_audible=is_audible,
                is_muted=is_muted,
                can_detach=detach_allowed,
                payload_factory=self._payload_factory,
                favicon_bytes=icon_bytes,
                parent=self._tiles_host,
            )
            tile.left_clicked.connect(self.tab_activated)
            tile.middle_clicked.connect(self.tab_close_requested)
            tile.hovered.connect(self.tab_hovered)
            tile.unhovered.connect(self.tab_unhovered)
            tile.detach_requested.connect(self.tab_detach_requested)
            tile.mute_requested.connect(self.tab_mute_requested)
            tile.copy_url_requested.connect(self.tab_copy_url_requested)
            tile.close_requested.connect(self.tab_close_requested)
            tile.drag_started.connect(self.tab_drag_started)
            tile.drag_moved.connect(self.tab_drag_moved)
            tile.drag_finished.connect(self.tab_drag_finished)
            tile.context_menu_opened.connect(self.context_menu_opened)
            tile.context_menu_closed.connect(self.context_menu_closed)
            self._tiles_layout.addWidget(tile, alignment=Qt.AlignmentFlag.AlignHCenter)
            self._tiles[tab.id] = tile
            self._tile_order.append(tab.id)

    def _decode_drag_payload(self, mime: QMimeData | None) -> DetachedTabTransferPayload | None:
        if mime is None or not mime.hasFormat(BOWSER_TAB_MIME):
            return None
        raw_bytes = bytes(mime.data(BOWSER_TAB_MIME))
        try:
            payload = DetachedTabTransferPayload.from_json(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if payload.source_window_id == self.window_id:
            return None
        return payload

    def _position_drop_indicator(self, insert_index: int) -> None:
        y = 10
        if self._tile_order:
            if insert_index <= 0:
                first_rect = self.tile_rect_in(self, self._tile_order[0])
                if first_rect is not None:
                    y = max(4, first_rect.top() - 3)
            elif insert_index >= len(self._tile_order):
                last_rect = self.tile_rect_in(self, self._tile_order[-1])
                if last_rect is not None:
                    y = last_rect.bottom() + 2
            else:
                target_rect = self.tile_rect_in(self, self._tile_order[insert_index])
                if target_rect is not None:
                    y = target_rect.top() - 3
        self._drop_indicator.setGeometry(8, y, max(12, self.width() - 16), 2)
        self._drop_indicator.show()
        self._drop_indicator.raise_()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        payload = self._decode_drag_payload(event.mimeData())
        if payload is None:
            event.ignore()
            return
        event.acceptProposedAction()
        cursor_y = int(event.position().y())
        idx = compute_drop_insert_index(cursor_y, self.tile_centers_y_in(self))
        if can_reattach_to_workspace(payload.is_ephemeral, self._workspace_is_ephemeral):
            self._position_drop_indicator(idx)
        else:
            self._drop_indicator.hide()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        payload = self._decode_drag_payload(event.mimeData())
        if payload is None:
            self._drop_indicator.hide()
            event.ignore()
            return
        event.acceptProposedAction()
        cursor_y = int(event.position().y())
        idx = compute_drop_insert_index(cursor_y, self.tile_centers_y_in(self))
        if can_reattach_to_workspace(payload.is_ephemeral, self._workspace_is_ephemeral):
            self._position_drop_indicator(idx)
        else:
            self._drop_indicator.hide()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._drop_indicator.hide()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drop_indicator.hide()
        payload = self._decode_drag_payload(event.mimeData())
        if payload is None:
            event.ignore()
            return
        if not can_reattach_to_workspace(payload.is_ephemeral, self._workspace_is_ephemeral):
            self.incompatible_drop_rejected.emit(
                "Cannot mix ephemeral and persistent workspace tabs."
            )
            event.ignore()
            return
        cursor_y = int(event.position().y())
        idx = compute_drop_insert_index(cursor_y, self.tile_centers_y_in(self))
        event.acceptProposedAction()
        self.tab_drop_requested.emit(payload, idx)
