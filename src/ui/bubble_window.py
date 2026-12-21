"""Single-tab Floating Favicon Bubble window with unified TabPreviewCard hover bridge."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QCursor,
    QEnterEvent,
    QFont,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from src.core.detach_bubble import (
    clamp_rect_to_available,
    compute_bridge_rect,
    compute_popover_geometry,
)
from src.core.models import Tab
from src.core.viewport import extract_hostname, hostname_monogram, monogram_color
from src.ui.tab_preview_card import TabPreviewCard, _load_pixmap
from src.ui.theme import build_stylesheet

BUBBLE_SIZE = 56
BUBBLE_HOVER_DWELL_MS = 120
BUBBLE_HOVER_GRACE_MS = 260


class FloatingFaviconBubble(QWidget):
    """Tiny 56x56 circular Dark Neon Glass bubble representing a single-tab Bowser window."""

    restore_requested = Signal()
    close_window_requested = Signal()
    mute_toggled = Signal()
    copy_url_requested = Signal(str)
    drag_started = Signal()
    drag_moved = Signal(object)
    drag_finished = Signal()
    dropped_at = Signal(object)

    def __init__(
        self,
        *,
        window_id: str,
        tab: Tab,
        accent_hex: str = "#00E5FF",
        favicon_bytes: bytes | None = None,
        thumb_bytes: bytes | None = None,
        is_audible: bool = False,
        is_muted: bool = False,
        hover_dwell_ms: int = BUBBLE_HOVER_DWELL_MS,
        hover_grace_ms: int = BUBBLE_HOVER_GRACE_MS,
    ) -> None:
        super().__init__(None)
        self.window_id = window_id
        self.setObjectName("FloatingFaviconBubble")
        self.setFixedSize(BUBBLE_SIZE, BUBBLE_SIZE)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        # Translucent canvas ONLY on this tiny pure-Qt bubble widget — never on MainWindow.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._tab: Tab = tab
        self._accent_hex: str = accent_hex or "#00E5FF"
        self._favicon_bytes: bytes | None = favicon_bytes
        self._thumb_bytes: bytes | None = thumb_bytes
        self._is_audible: bool = bool(is_audible)
        self._is_muted: bool = bool(is_muted)
        self._disposed: bool = False

        self._press_global: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragging: bool = False
        self._menu_open: bool = False

        self.preview_card = TabPreviewCard(parent=None, mode="bubble")
        self.preview_card.setStyleSheet(build_stylesheet(self._accent_hex))
        self.preview_card.restore_requested.connect(self._on_card_restore)
        self.preview_card.copy_url_requested.connect(self.copy_url_requested)
        self.preview_card.mute_tab_requested.connect(lambda _tid: self.mute_toggled.emit())
        self.preview_card.close_tab_requested.connect(lambda _tid: self.close_window_requested.emit())
        self.preview_card.dismissed.connect(self.hide_preview_immediately)
        self.preview_card.installEventFilter(self)
        self.preview_card.hide()

        self._hover_dwell_timer = QTimer(self)
        self._hover_dwell_timer.setSingleShot(True)
        self._hover_dwell_timer.setInterval(max(0, int(hover_dwell_ms)))
        self._hover_dwell_timer.timeout.connect(self.show_preview_now)

        self._hover_grace_timer = QTimer(self)
        self._hover_grace_timer.setSingleShot(True)
        self._hover_grace_timer.setInterval(max(0, int(hover_grace_ms)))
        self._hover_grace_timer.timeout.connect(self._on_grace_timeout)

        self.setToolTip(f"{tab.title or tab.url or 'Bowser Bubble'} — Double-click to open window")

    @property
    def tab(self) -> Tab:
        return self._tab

    @property
    def is_dragging(self) -> bool:
        return self._dragging

    def update_state(
        self,
        tab: Tab,
        accent_hex: str,
        favicon_bytes: bytes | None,
        thumb_bytes: bytes | None,
        *,
        is_audible: bool = False,
        is_muted: bool = False,
    ) -> None:
        """Refresh bubble ring color, favicon/monogram, audio badge, and open preview card."""
        self._tab = tab
        self._accent_hex = accent_hex or "#00E5FF"
        self._favicon_bytes = favicon_bytes
        self._thumb_bytes = thumb_bytes
        self._is_audible = bool(is_audible)
        self._is_muted = bool(is_muted)
        self.setToolTip(f"{tab.title or tab.url or 'Bowser Bubble'} — Double-click to open window")
        self.preview_card.setStyleSheet(build_stylesheet(self._accent_hex))
        if self.preview_card.isVisible():
            self.show_preview_now()
        self.update()

    def _screen_avail_rect(self) -> tuple[int, int, int, int]:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            a = screen.availableGeometry()
            return (a.x(), a.y(), a.width(), a.height())
        return (0, 0, 1280, 720)

    def _anchor_rect_tuple(self) -> tuple[int, int, int, int]:
        g = self.geometry()
        return (g.x(), g.y(), g.width(), g.height())

    def is_point_in_hover_zone(self, gx: int, gy: int) -> bool:
        """Return True if global point lies inside the bubble, preview card, or bridge rect."""
        ax, ay, aw, ah = self._anchor_rect_tuple()
        if QRect(ax, ay, aw, ah).contains(gx, gy):
            return True
        if not self.preview_card.isVisible():
            return False
        cg = self.preview_card.geometry()
        card_rect = (cg.x(), cg.y(), cg.width(), cg.height())
        if cg.contains(gx, gy):
            return True
        bx, by, bw, bh = compute_bridge_rect((ax, ay, aw, ah), card_rect)
        return QRect(bx, by, bw, bh).contains(gx, gy)

    def show_preview_now(self) -> None:
        """Populate, clamp, and show the floating TabPreviewCard beside the bubble."""
        if self._disposed or self._dragging or self._menu_open:
            return
        self.preview_card.show_for(
            self._tab,
            self._thumb_bytes,
            is_audible=self._is_audible,
            is_muted=self._is_muted,
            can_detach=False,
        )
        card_size = (self.preview_card.width(), self.preview_card.height())
        px, py, _pw, _ph = compute_popover_geometry(
            self._anchor_rect_tuple(),
            card_size,
            self._screen_avail_rect(),
            gap=8,
        )
        self.preview_card.move(px, py)
        self.preview_card.show()
        self.preview_card.raise_()

    def hide_preview_immediately(self) -> None:
        """Cancel hover timers and immediately dismiss the preview card."""
        self._hover_dwell_timer.stop()
        self._hover_grace_timer.stop()
        if self.preview_card.isVisible():
            self.preview_card.hide()

    def _on_card_restore(self) -> None:
        self.hide_preview_immediately()
        self.restore_requested.emit()

    def _on_grace_timeout(self) -> None:
        pos = QCursor.pos()
        if not self.is_point_in_hover_zone(pos.x(), pos.y()):
            self.preview_card.hide()

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        accent = QColor(self._accent_hex)
        outer_glow = QColor(accent)
        outer_glow.setAlpha(72)

        # Subtle outer neon halo
        halo_pen = QPen(outer_glow, 3.0)
        painter.setPen(halo_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(2.5, 2.5, BUBBLE_SIZE - 5.0, BUBBLE_SIZE - 5.0))

        # Obsidian glass circle body + 2px accent border
        body_rect = QRectF(4.0, 4.0, BUBBLE_SIZE - 8.0, BUBBLE_SIZE - 8.0)
        painter.setBrush(QColor(15, 20, 34, 236))
        painter.setPen(QPen(accent, 2.0))
        painter.drawEllipse(body_rect)

        pixmap = _load_pixmap(self._favicon_bytes)
        if pixmap is not None:
            scaled = pixmap.scaled(
                28,
                28,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            dx = (BUBBLE_SIZE - scaled.width()) // 2
            dy = (BUBBLE_SIZE - scaled.height()) // 2
            painter.drawPixmap(dx, dy, scaled)
        else:
            glyph = hostname_monogram(self._tab.url, self._tab.title, max_chars=2)
            seed = extract_hostname(self._tab.url) or self._tab.title
            font = QFont(self.font())
            font.setPointSize(13 if len(glyph) == 1 else 11)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(monogram_color(seed)))
            painter.drawText(body_rect, Qt.AlignmentFlag.AlignCenter, glyph)

        if self._is_muted or self._is_audible:
            badge_rect = QRectF(BUBBLE_SIZE - 20.0, BUBBLE_SIZE - 20.0, 18.0, 18.0)
            painter.setBrush(QColor(11, 14, 23, 240))
            painter.setPen(QPen(accent, 1.2))
            painter.drawEllipse(badge_rect)
            bfont = QFont(self.font())
            bfont.setPointSize(8)
            painter.setFont(bfont)
            painter.setPen(QColor("#F1F5FF"))
            painter.drawText(
                badge_rect,
                Qt.AlignmentFlag.AlignCenter,
                "🔇" if self._is_muted else "🔊",
            )

        painter.end()

    def build_context_menu(self, parent: QWidget | None = None) -> QMenu:
        menu = QMenu(parent or self)
        menu.setObjectName("BowserContextMenu")
        restore_act = menu.addAction("↗ Restore Full Window")
        mute_label = "🔇 Unmute Audio" if self._is_muted else "🔊 Mute Audio"
        mute_act = menu.addAction(mute_label)
        menu.addSeparator()
        close_act = menu.addAction("✕ Close Window")

        restore_act.triggered.connect(lambda _c=False: self.restore_requested.emit())
        mute_act.triggered.connect(lambda _c=False: self.mute_toggled.emit())
        close_act.triggered.connect(lambda _c=False: self.close_window_requested.emit())
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.hide_preview_immediately()
        menu = self.build_context_menu(self)
        self._menu_open = True
        try:
            menu.exec(event.globalPos())
        finally:
            self._menu_open = False
            menu.deleteLater()

    def enterEvent(self, event: QEnterEvent) -> None:
        self._hover_grace_timer.stop()
        if not self._dragging and not self._menu_open:
            if self._hover_dwell_timer.interval() == 0:
                self.show_preview_now()
            else:
                self._hover_dwell_timer.start()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hover_dwell_timer.stop()
        if self.preview_card.isVisible():
            self._hover_grace_timer.start()
        super().leaveEvent(event)

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: ANN001, N802
        if watched is self.preview_card:
            etype = event.type()
            if etype == QEvent.Type.Enter:
                self._hover_grace_timer.stop()
            elif etype == QEvent.Type.Leave:
                self._hover_grace_timer.start()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            gpos = event.globalPosition().toPoint()
            self._press_global = gpos
            self._drag_offset = gpos - self.frameGeometry().topLeft()
            self._dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._press_global is not None
            and self._drag_offset is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            gpos = event.globalPosition().toPoint()
            threshold = max(6, QApplication.startDragDistance())
            if not self._dragging and (gpos - self._press_global).manhattanLength() >= threshold:
                self._dragging = True
                self.hide_preview_immediately()
                self.drag_started.emit()
            if self._dragging:
                desired = gpos - self._drag_offset
                vx, vy, vw, vh = self._screen_avail_rect()
                cx, cy, _cw, _ch = clamp_rect_to_available(
                    desired.x(),
                    desired.y(),
                    self.width(),
                    self.height(),
                    vx,
                    vy,
                    vw,
                    vh,
                )
                self.move(cx, cy)
                self.drag_moved.emit(gpos)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._press_global is not None:
            gpos = event.globalPosition().toPoint()
            was_dragging = self._dragging
            self._press_global = None
            self._drag_offset = None
            self._dragging = False
            if was_dragging:
                self.drag_finished.emit()
                self.dropped_at.emit(gpos)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = None
            self._drag_offset = None
            self._dragging = False
            self.hide_preview_immediately()
            self.restore_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._hover_dwell_timer.stop()
        self._hover_grace_timer.stop()
        try:
            self.preview_card.removeEventFilter(self)
        except Exception:
            pass
        self.preview_card.hide()
        self.preview_card.deleteLater()
        self.hide()
        self.close()
        self.deleteLater()


class DragGhostBubble(QWidget):
    """Non-interactive circular Dark Neon Glass ghost bubble following the cursor during tab drag."""

    def __init__(
        self,
        *,
        tab: Tab,
        accent_hex: str = "#00E5FF",
        favicon_bytes: bytes | None = None,
    ) -> None:
        super().__init__(None)
        self.setObjectName("DragGhostBubble")
        self.setFixedSize(BUBBLE_SIZE, BUBBLE_SIZE)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._tab = tab
        self._accent_hex = accent_hex or "#00E5FF"
        self._favicon_bytes = favicon_bytes

    def move_centered_on(self, global_pos: QPoint) -> None:
        self.move(global_pos.x() - BUBBLE_SIZE // 2, global_pos.y() - BUBBLE_SIZE // 2)

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        accent = QColor(self._accent_hex)
        outer_glow = QColor(accent)
        outer_glow.setAlpha(95)

        painter.setPen(QPen(outer_glow, 3.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(2.5, 2.5, BUBBLE_SIZE - 5.0, BUBBLE_SIZE - 5.0))

        body_rect = QRectF(4.0, 4.0, BUBBLE_SIZE - 8.0, BUBBLE_SIZE - 8.0)
        painter.setBrush(QColor(15, 20, 34, 224))
        painter.setPen(QPen(accent, 2.0))
        painter.drawEllipse(body_rect)

        pixmap = _load_pixmap(self._favicon_bytes)
        if pixmap is not None:
            scaled = pixmap.scaled(
                28,
                28,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            dx = (BUBBLE_SIZE - scaled.width()) // 2
            dy = (BUBBLE_SIZE - scaled.height()) // 2
            painter.drawPixmap(dx, dy, scaled)
        else:
            glyph = hostname_monogram(self._tab.url, self._tab.title, max_chars=2)
            seed = extract_hostname(self._tab.url) or self._tab.title
            font = QFont(self.font())
            font.setPointSize(13 if len(glyph) == 1 else 11)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(monogram_color(seed)))
            painter.drawText(body_rect, Qt.AlignmentFlag.AlignCenter, glyph)

        painter.end()

    def dispose(self) -> None:
        self.hide()
        self.close()
        self.deleteLater()
