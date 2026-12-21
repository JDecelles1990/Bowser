"""Offscreen tests for Pass 13: multi-window detach/reattach, floating bubble, and hover cards."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from src.core.detach_bubble import (
    BOWSER_TAB_MIME,
    DetachedTabTransferPayload,
    can_detach_tab,
    can_enter_bubble_mode,
    can_reattach_to_workspace,
    cascade_bubble_origin,
    clamp_rect_to_available,
    compute_bridge_rect,
    compute_drop_insert_index,
    compute_popover_geometry,
    should_tear_off_tab,
)
from src.core.hover import HoverState
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.bubble_window import FloatingFaviconBubble
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport
from src.ui.window_manager import WindowManager


class _FakeProfileManager:
    def __init__(self) -> None:
        self.shutdown_calls = 0

    def set_download_handler(self, _handler) -> None:  # noqa: ANN001
        pass

    def shutdown(self) -> None:
        self.shutdown_calls += 1


def _make_png(color: tuple[int, int, int] = (0, 229, 255)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_manager_env(
    tmp_path: Path,
) -> tuple[DatabaseManager, BrowserService, _FakeProfileManager, WindowManager, MainWindow]:
    db = DatabaseManager(tmp_path / "bowser.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    service = BrowserService(BrowserRepository(db))
    fake_pm = _FakeProfileManager()
    registry = ShortcutRegistry()
    clock = [0.0]

    manager = WindowManager(
        service=service,
        shortcut_registry=registry,
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        profile_manager=fake_pm,  # type: ignore[arg-type]
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
        tab_preview_delay_ms=0,
        clock_ms=lambda: clock[0],
    )
    primary = MainWindow(
        service=service,
        shortcut_registry=registry,
        viewport_factory=manager.viewport_factory,
        profile_manager=fake_pm,  # type: ignore[arg-type]
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
        tab_preview_delay_ms=0,
        clock_ms=lambda: clock[0],
        window_id="main",
        window_manager=manager,
    )
    manager.register_window(primary, primary=True)
    primary.resize(1200, 760)
    primary.show()
    return db, service, fake_pm, manager, primary


def _mouse_event(
    etype: QEvent.Type,
    local_pos: QPointF,
    global_pos: QPointF,
    button: Qt.MouseButton,
    buttons: Qt.MouseButton,
) -> QMouseEvent:
    return QMouseEvent(
        etype,
        local_pos,
        global_pos,
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def test_pure_detach_bubble_helpers_and_payload_codec() -> None:
    assert BOWSER_TAB_MIME == "application/x-bowser-tab-transfer"

    assert can_detach_tab(0) is False
    assert can_detach_tab(1) is False
    assert can_detach_tab(2) is True

    assert can_enter_bubble_mode(0) is False
    assert can_enter_bubble_mode(1) is True
    assert can_enter_bubble_mode(2) is False

    assert can_reattach_to_workspace(False, False) is True
    assert can_reattach_to_workspace(True, True) is True
    assert can_reattach_to_workspace(True, False) is False
    assert can_reattach_to_workspace(False, True) is False

    assert compute_drop_insert_index(10, []) == 0
    assert compute_drop_insert_index(10, [30, 80, 130]) == 0
    assert compute_drop_insert_index(50, [30, 80, 130]) == 1
    assert compute_drop_insert_index(80, [30, 80, 130]) == 2
    assert compute_drop_insert_index(200, [30, 80, 130]) == 3

    # Clamps negative coords and shrinks oversized windows
    assert clamp_rect_to_available(-100, -50, 2000, 1500, 0, 0, 1280, 720) == (0, 0, 1280, 720)
    assert clamp_rect_to_available(1100, 600, 400, 300, 0, 0, 1280, 720) == (880, 420, 400, 300)

    # Popover prefers right, flips left near right screen edge
    right_geom = compute_popover_geometry((100, 100, 56, 56), (300, 220), (0, 0, 1280, 720), gap=8)
    assert right_geom[0] == 164
    left_geom = compute_popover_geometry((1180, 600, 56, 56), (300, 220), (0, 0, 1280, 720), gap=8)
    assert left_geom[0] == 1180 - 8 - 300
    assert left_geom[1] + left_geom[3] <= 720

    # Bridge rect spans exact horizontal gap between anchor and card
    assert compute_bridge_rect((100, 100, 56, 56), (164, 90, 300, 220)) == (156, 90, 8, 220)
    assert compute_bridge_rect((500, 100, 56, 56), (192, 100, 300, 220)) == (492, 100, 8, 220)

    # Bubble cascade offsets collisions by 64px
    o1 = cascade_bubble_origin(1000, 400, 56, [], (0, 0, 1280, 720))
    o2 = cascade_bubble_origin(1000, 400, 56, [o1], (0, 0, 1280, 720))
    assert o1 == (1000, 400)
    assert o2 != o1 and abs(o2[1] - o1[1]) == 64

    # Tear-off geometry: outside window OR pulled clearly past rail (works maximized!)
    assert should_tear_off_tab((900, 300), (0, 0, 800, 600), (10, 200, 60, 200)) is True
    assert should_tear_off_tab((300, 300), (0, 0, 1920, 1080), (10, 200, 60, 200)) is True
    assert should_tear_off_tab((40, 250), (0, 0, 1920, 1080), (10, 200, 60, 200)) is False
    assert should_tear_off_tab((120, 250), (0, 0, 1920, 1080), (10, 200, 60, 200)) is False

    # Payload round-trip & strict validation
    payload = DetachedTabTransferPayload(
        source_window_id="win_1",
        tab_id=42,
        workspace_id=3,
        is_ephemeral=False,
        url="https://example.com/café",
        title="Café Docs",
        favicon_path="fav.png",
        thumbnail_path="thumb.jpg",
        is_muted=True,
        is_audible=True,
    )
    decoded = DetachedTabTransferPayload.from_json(payload.to_json())
    assert decoded == payload

    for bad_json in (
        "not json",
        "[]",
        '{"source_window_id": "", "tab_id": 1, "workspace_id": 1, "is_ephemeral": false, "url": "https://x", "title": "x"}',
        '{"source_window_id": "m", "tab_id": true, "workspace_id": 1, "is_ephemeral": false, "url": "https://x", "title": "x"}',
        '{"source_window_id": "m", "tab_id": 1, "workspace_id": 1, "is_ephemeral": "no", "url": "https://x", "title": "x"}',
    ):
        with pytest.raises(ValueError):
            DetachedTabTransferPayload.from_json(bad_json)


def test_detach_live_viewport_drag_reveal_reattach_and_shutdown_lifetime(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service, fake_pm, manager, primary = _make_manager_env(tmp_path)
    try:
        ws = primary.active_workspace()
        t1 = primary.active_window_tab()
        assert t1 is not None
        vp1 = primary.active_viewport()
        assert isinstance(vp1, StubViewport)
        vp1.load_url("https://one.example.com")

        t2 = service.open_tab(ws.id, "https://two.example.com", "Tab Two", activate=True)
        primary._sync_active_workspace_ui(show_toast=False)
        vp2 = primary._tab_viewports[t2.id]
        assert isinstance(vp2, StubViewport)
        vp2.set_muted(True)

        assert len(primary.window_tabs()) == 2
        assert primary.top_pill.bubble_btn.isEnabled() is False

        # Detach tab 2 -> spawns second MainWindow with EXACT SAME StubViewport object
        detached = primary.detach_tab(t2.id)
        qapp.processEvents()
        assert detached is not None
        assert len(manager.windows()) == 2
        assert detached.window_tabs() == [service.repo.get_tab(t2.id)]
        assert [t.id for t in primary.window_tabs()] == [t1.id]
        assert detached._tab_viewports[t2.id] is vp2
        assert vp2.is_disposed is False
        assert vp2.is_muted() is True

        # Source window now owns 1 tab -> cannot detach again, CAN bubble!
        assert primary.top_pill.bubble_btn.isEnabled() is True
        assert detached.top_pill.bubble_btn.isEnabled() is True
        assert detached.detach_tab(t2.id) is None
        assert "Bubble Mode" in detached.toast._label.text()

        # Drag broadcast reveals compatible sibling LeftTabRail and collapses when finished
        assert primary.left_tab_rail.isVisible() is False
        manager.notify_tab_drag_started(detached.window_id, is_ephemeral=False)
        qapp.processEvents()
        assert primary.left_tab_rail.isVisible() is True
        assert primary.left_tab_rail.property("dragTarget") is True
        manager.notify_tab_drag_finished()
        qapp.processEvents()
        assert primary.left_tab_rail.isVisible() is False
        assert primary.left_tab_rail.property("dragTarget") is False

        # Reattach tab 2 at insert_index=0 -> exact viewport preserved, order updated, empty detached closed
        payload = detached.build_tab_transfer_payload(t2.id)
        assert payload is not None
        assert manager.reattach_tab(payload, primary.window_id, insert_index=0) is True
        qapp.processEvents()
        assert [t.id for t in primary.window_tabs()] == [t2.id, t1.id]
        assert primary._tab_viewports[t2.id] is vp2
        assert vp2.is_muted() is True
        assert len(manager.windows()) == 1
        assert fake_pm.shutdown_calls == 0

        # Ephemeral <-> Persistent cross-reattach is rejected
        eph_ws = service.create_ephemeral_workspace("Secret Mission", "https://eph.example.com")
        eph_tab = service.get_active_tab(eph_ws.id)
        assert eph_tab is not None
        eph_payload = DetachedTabTransferPayload(
            source_window_id="win_eph",
            tab_id=eph_tab.id,
            workspace_id=eph_ws.id,
            is_ephemeral=True,
            url="https://eph.example.com",
            title="Secret",
        )
        assert manager.reattach_tab(eph_payload, primary.window_id, 0) is False

        # Closing the final window triggers ProfileManager.shutdown() strictly once
        primary._force_quit = True
        primary.close()
        qapp.processEvents()
        assert fake_pm.shutdown_calls == 1
    finally:
        db.close()


def test_bubble_mode_click_drag_reattach_autorestore_and_hover_cards(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service, fake_pm, manager, primary = _make_manager_env(tmp_path)
    try:
        ws = primary.active_workspace()
        t1 = primary.active_window_tab()
        assert t1 is not None
        t2 = service.open_tab(ws.id, "https://bubble.example.com", "Bubble Site", activate=True)
        primary._sync_active_workspace_ui(show_toast=False)
        primary._tab_viewports[t2.id].trigger_stub_icon(_make_png())
        primary._tab_viewports[t2.id].trigger_stub_audible(True)

        # Primary has 2 tabs -> cannot enter bubble mode
        assert primary.enter_bubble_mode() is False

        # Detach tab 2 -> detached window has 1 tab even while DB has 2 tabs total
        detached = primary.detach_tab(t2.id)
        qapp.processEvents()
        assert detached is not None
        assert detached.enter_bubble_mode() is True
        qapp.processEvents()
        assert detached.is_bubbled is True
        assert detached.isVisible() is False
        bubble = detached.bubble_window
        assert isinstance(bubble, FloatingFaviconBubble)
        assert bubble.isVisible() is True

        # Unified TabPreviewCard on FloatingFaviconBubble: hover, bridge rect, mute/copy, drag dismiss
        bubble.show_preview_now()
        qapp.processEvents()
        assert bubble.preview_card.isVisible() is True
        assert bubble.preview_card.mode == "bubble"
        assert bubble.preview_card.mute_btn.isVisible() is True
        assert bubble.preview_card.detach_or_restore_btn.isEnabled() is True

        bg = bubble.geometry()
        cg = bubble.preview_card.geometry()
        assert bubble.is_point_in_hover_zone(bg.center().x(), bg.center().y()) is True
        assert bubble.is_point_in_hover_zone(cg.center().x(), cg.center().y()) is True
        bx, by, bw, bh = compute_bridge_rect(
            (bg.x(), bg.y(), bg.width(), bg.height()),
            (cg.x(), cg.y(), cg.width(), cg.height()),
        )
        assert bubble.is_point_in_hover_zone(bx + bw // 2, by + bh // 2) is True

        # Mute from bubble card updates live viewport
        bubble.preview_card.mute_btn.click()
        assert detached._tab_viewports[t2.id].is_muted() is True

        # Copy URL from bubble card
        bubble.preview_card.copy_url_btn.click()
        assert qapp.clipboard().text() == "https://bubble.example.com"

        # Drag >= threshold hides preview card and moves bubble without restoring
        start_pos = bubble.pos()
        press_g = QPointF(start_pos.x() + 28, start_pos.y() + 28)
        move_g = QPointF(start_pos.x() - 40, start_pos.y() - 40)
        bubble.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, QPointF(28, 28), press_g, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        bubble.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(28, 28), move_g, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        )
        assert bubble.preview_card.isVisible() is False
        assert primary.left_tab_rail.isVisible() is True
        bubble.mouseReleaseEvent(
            _mouse_event(QEvent.Type.MouseButtonRelease, QPointF(28, 28), move_g, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        qapp.processEvents()
        assert detached.is_bubbled is True
        assert primary.left_tab_rail.isVisible() is False

        # Single left-click (< drag threshold) keeps the bubble intact
        cur = bubble.pos()
        click_g = QPointF(cur.x() + 28, cur.y() + 28)
        bubble.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, QPointF(28, 28), click_g, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        bubble.mouseReleaseEvent(
            _mouse_event(QEvent.Type.MouseButtonRelease, QPointF(28, 28), click_g, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        qapp.processEvents()
        assert detached.is_bubbled is True
        assert detached.isVisible() is False

        # Double-click opens/restores MainWindow and closes bubble
        bubble.mouseDoubleClickEvent(
            _mouse_event(QEvent.Type.MouseButtonDblClick, QPointF(28, 28), click_g, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        qapp.processEvents()
        assert detached.is_bubbled is False
        assert detached.isVisible() is True

        # Opening a 2nd tab while bubbled auto-restores MainWindow
        assert detached.enter_bubble_mode() is True
        qapp.processEvents()
        assert detached.is_bubbled is True
        extra = service.open_tab(ws.id, "https://second.example.com", "Second")
        detached._register_new_tab_owner(extra)
        qapp.processEvents()
        assert detached.is_bubbled is False
        assert detached.isVisible() is True
        detached._close_tab_by_id(extra.id)

        # Bubble right-click menu closes hidden backing MainWindow cleanly
        assert detached.enter_bubble_mode() is True
        b2 = detached.bubble_window
        assert b2 is not None
        menu = b2.build_context_menu()
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert labels == ["↗ Restore Full Window", "🔇 Unmute Audio", "✕ Close Window"]
        menu.deleteLater()

        # Reattach by dropping bubble onto primary LeftTabRail global geometry
        primary.set_external_drag_target(True)
        qapp.processEvents()
        drop_pt = primary.left_tab_rail_global_rect().center()
        assert manager.try_reattach_bubble_at(detached.window_id, drop_pt) is True
        primary.set_external_drag_target(False)
        qapp.processEvents()
        assert len(manager.windows()) == 1
        assert len(primary.window_tabs()) == 2
        assert fake_pm.shutdown_calls == 0

        # Rail TabPreviewCard shows Detach button enabled on multi-tab window
        primary.refresh_left_tab_rail()
        primary.left_tab_rail.show()
        primary.show_tab_preview(t2.id)
        qapp.processEvents()
        assert primary.tab_preview_card.mode == "rail"
        assert primary.tab_preview_card.detach_or_restore_btn.isEnabled() is True

        # Detach again and test closing via bubble right-click '✕ Close Window'
        d2 = primary.detach_tab(t2.id)
        assert d2 is not None
        assert d2.enter_bubble_mode() is True
        d2._on_bubble_close_window_requested()
        qapp.processEvents()
        assert len(manager.windows()) == 1
        assert fake_pm.shutdown_calls == 0
        assert service.repo.get_tab(t2.id) is None

        primary._force_quit = True
        primary.close()
        assert fake_pm.shutdown_calls == 1
    finally:
        db.close()


def test_drag_tab_out_of_window_creates_bubble_and_double_click_opens_window(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service, fake_pm, manager, primary = _make_manager_env(tmp_path)
    try:
        ws = primary.active_workspace()
        primary.setGeometry(40, 40, 1100, 700)
        t1 = primary.active_window_tab()
        assert t1 is not None
        t2 = service.open_tab(ws.id, "https://dragout.example.com", "Drag Out Tab", activate=True)
        primary._sync_active_workspace_ui(show_toast=False)
        primary.refresh_left_tab_rail()
        primary.left_hover.lock_focus()
        primary._sync_hover_overlays()
        qapp.processEvents()
        vp2 = primary._tab_viewports[t2.id]
        assert isinstance(vp2, StubViewport)

        tile2 = primary.left_tab_rail.tile(t2.id)
        assert tile2 is not None
        start_local = QPointF(20, 20)
        start_global = QPointF(tile2.mapToGlobal(QPoint(20, 20)))

        # 1) Dragging a short distance and releasing ON the rail keeps it in primary
        near_global = QPointF(start_global.x() + 18, start_global.y() + 6)
        tile2.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, start_local, start_global, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        tile2.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(38, 26), near_global, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        )
        assert primary.left_hover.state == HoverState.FOCUS_LOCKED
        assert primary._drag_ghost is not None and primary._drag_ghost.isVisible() is True
        tile2.mouseReleaseEvent(
            _mouse_event(QEvent.Type.MouseButtonRelease, QPointF(38, 26), near_global, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        qapp.processEvents()
        assert primary._drag_ghost is None
        assert len(manager.windows()) == 1
        assert len(primary.window_tabs()) == 2

        # 2) Pulling tab RIGHT past the rail inside a large/maximized window tears off to a bubble!
        tile2 = primary.left_tab_rail.tile(t2.id)
        assert tile2 is not None
        start_global = QPointF(tile2.mapToGlobal(QPoint(20, 20)))
        tear_global = QPointF(start_global.x() + 260, start_global.y() + 40)
        tile2.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, start_local, start_global, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        tile2.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(280, 60), tear_global, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        )
        tile2.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(290, 60), QPointF(tear_global.x() + 10, tear_global.y()), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        )
        assert primary._drag_ghost is not None and primary._drag_ghost.isVisible() is True
        tile2.mouseReleaseEvent(
            _mouse_event(QEvent.Type.MouseButtonRelease, QPointF(290, 60), tear_global, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        qapp.processEvents()
        assert primary._drag_ghost is None
        assert len(manager.windows()) == 2
        assert [t.id for t in primary.window_tabs()] == [t1.id]

        detached = next(w for w in manager.windows() if w.window_id != primary.window_id)
        assert detached.is_bubbled is True
        assert detached.isVisible() is False
        assert detached._tab_viewports[t2.id] is vp2
        bubble = detached.bubble_window
        assert isinstance(bubble, FloatingFaviconBubble)
        assert bubble.isVisible() is True
        assert "double-click" in bubble.toolTip().lower()

        # Single-click keeps the bubble intact
        cur = bubble.pos()
        click_g = QPointF(cur.x() + 28, cur.y() + 28)
        bubble.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, QPointF(28, 28), click_g, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        bubble.mouseReleaseEvent(
            _mouse_event(QEvent.Type.MouseButtonRelease, QPointF(28, 28), click_g, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        qapp.processEvents()
        assert detached.is_bubbled is True
        assert detached.isVisible() is False

        # Double-click opens the full detached Bowser window with the live viewport intact
        bubble.mouseDoubleClickEvent(
            _mouse_event(QEvent.Type.MouseButtonDblClick, QPointF(28, 28), click_g, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        qapp.processEvents()
        assert detached.is_bubbled is False
        assert detached.isVisible() is True
        assert detached._tab_viewports[t2.id] is vp2

        # 3) Dragging the detached window's tile back onto primary's LeftTabRail shows drop indicator & reattaches!
        detached.refresh_left_tab_rail()
        detached.left_hover.lock_focus()
        detached._sync_hover_overlays()
        qapp.processEvents()
        dtile = detached.left_tab_rail.tile(t2.id)
        assert dtile is not None
        d_start = QPointF(dtile.mapToGlobal(QPoint(20, 20)))
        primary_rail_pt = QPointF(primary.left_tab_rail_global_rect().center())
        dtile.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, start_local, d_start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        dtile.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(40, 40), QPointF(d_start.x() + 20, d_start.y() + 20), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        )
        assert primary.left_tab_rail.isVisible() is True
        dtile.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(60, 60), primary_rail_pt, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        )
        assert primary.left_tab_rail._drop_indicator.isVisible() is True
        dtile.mouseReleaseEvent(
            _mouse_event(QEvent.Type.MouseButtonRelease, QPointF(60, 60), primary_rail_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        qapp.processEvents()
        assert len(manager.windows()) == 1
        assert primary._tab_viewports[t2.id] is vp2

        # 4) Dragging the sole tab of a 1-tab window out collapses it into a bubble
        primary._close_tab_by_id(t1.id)
        qapp.processEvents()
        assert len(primary.window_tabs()) == 1
        outside_pt = QPoint(primary.frameGeometry().right() + 120, primary.frameGeometry().top() + 120)
        primary._on_left_rail_drag_finished(t2.id, outside_pt)
        qapp.processEvents()
        assert primary.is_bubbled is True
        assert primary.isVisible() is False

        primary._on_bubble_close_window_requested()
        qapp.processEvents()
        assert fake_pm.shutdown_calls == 1
    finally:
        db.close()
