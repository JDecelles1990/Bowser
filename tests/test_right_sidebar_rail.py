"""Offscreen tests for paired Right Sidebar Rail + SidePane and real Side-App favicons."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QRect

from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.frameless_win32 import (
    HTBOTTOMRIGHT,
    HTRIGHT,
    HTTOP,
    HTTOPLEFT,
    HTTOPRIGHT,
    handle_win32_nchittest,
)
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_png(width: int, height: int, color: tuple[int, int, int] = (0, 229, 255)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_service_and_db(tmp_path: Path) -> tuple[DatabaseManager, BrowserService]:
    db = DatabaseManager(tmp_path / "bowser.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    return db, BrowserService(BrowserRepository(db))


def _make_window(service: BrowserService, tmp_path: Path) -> MainWindow:
    registry = ShortcutRegistry()

    def _factory(profile_key: str, is_ephemeral: bool, view_mode: str) -> ViewportProtocol:
        return StubViewport(profile_key, is_ephemeral=is_ephemeral, view_mode=view_mode)

    win = MainWindow(
        service=service,
        shortcut_registry=registry,
        viewport_factory=_factory,
        profile_manager=None,
        data_dir=tmp_path,
    )
    win.resize(1280, 800)
    win.show()
    return win


def test_migration_005_side_app_favicons_idempotent(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "mig5.db")
    try:
        assert 5 in apply_migrations(db)
        assert apply_migrations(db) == []
        seed_defaults_if_empty(db)

        repo = BrowserRepository(db)
        app = repo.list_side_apps()[0]
        assert app.favicon_path == ""

        updated = repo.update_side_app_favicon_path(app.id, "C:/fake/side_app_1.png")
        assert updated is not None and updated.favicon_path == "C:/fake/side_app_1.png"

        # Simulate pre-existing favicon_path column when Migration 5 re-runs.
        with db.transaction() as tx:
            tx.execute("DELETE FROM schema_migrations WHERE version = 5")
        assert apply_migrations(db) == [5]
    finally:
        db.close()


def test_paired_right_sidebar_rail_and_side_pane_docked_and_floating(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        apps = service.list_side_apps()
        assert len(apps) >= 2
        app1, app2 = apps[0], apps[1]

        # Closed state: rail hidden, zero right margin reservation
        assert win.side_pane.isVisible() is False
        assert win.right_popover.isVisible() is False
        assert win._focus_layout.contentsMargins().right() == 0

        # Open Side-App #1 -> both SidePane and Right Sidebar Rail stay visible
        win.open_side_app(app1.id)
        qapp.processEvents()
        assert win.side_pane.isVisible() is True
        assert win.right_popover.isVisible() is True
        assert win.right_nub.isVisible() is False
        assert win.side_pane.active_app.id == app1.id
        assert win.right_popover.button_for(app1.id).property("active") is True
        assert win.right_popover.button_for(app2.id).property("active") is False

        # Docked mode: SidePane right edge never overlaps Right Sidebar Rail
        pane_right_in_win = win.side_pane.mapTo(win, QPoint(win.side_pane.width(), 0)).x()
        rail_left = win.right_popover.geometry().left()
        assert pane_right_in_win <= rail_left

        # Floating mode: SidePane sits cleanly left of Right Sidebar Rail with both visible
        win.side_pane.dock_btn.click()
        qapp.processEvents()
        assert win.side_pane.is_floating is True
        assert win.side_pane.isVisible() is True
        assert win.right_popover.isVisible() is True
        assert win.side_pane.geometry().right() < win.right_popover.geometry().left()
        assert win.right_popover.geometry().right() <= win.width()

        # Switch back to Docked and click Side-App #2 directly on the rail
        win.side_pane.dock_btn.click()
        qapp.processEvents()
        win.right_popover.button_for(app2.id).click()
        qapp.processEvents()
        assert win.side_pane.isVisible() is True
        assert win.right_popover.isVisible() is True
        assert win.side_pane.active_app.id == app2.id
        assert win.right_popover.button_for(app2.id).property("active") is True
        assert win.right_popover.button_for(app1.id).property("active") is False

        # Clicking the already-active rail icon collapses SidePane & hides rail
        win.right_popover.button_for(app2.id).click()
        qapp.processEvents()
        assert win.side_pane.isVisible() is False
        assert win.right_popover.isVisible() is False
        assert win.right_nub.isVisible() is True
        assert win._focus_layout.contentsMargins().right() == 0

        # Close via × button hides both SidePane and rail
        win.open_side_app(app1.id)
        qapp.processEvents()
        win.side_pane.close_btn.click()
        qapp.processEvents()
        assert win.side_pane.isVisible() is False
        assert win.right_popover.isVisible() is False

        # Close via Alt+R (toggle_side_pane) hides both SidePane and rail
        win.open_side_app(app1.id)
        qapp.processEvents()
        win.handle_action("toggle_side_pane")
        qapp.processEvents()
        assert win.side_pane.isVisible() is False
        assert win.right_popover.isVisible() is False
    finally:
        win.close()
        db.close()


def test_pin_side_app_favicon_copy_monogram_fallback_live_icon_and_unpin(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        # 1. Active tab WITH cached favicon -> saves dedicated side_app_<id>.png & shows QIcon
        win._on_spotlight_submitted("https://github.com/JDecelles1990/Bowser")
        tab = service.get_active_tab(win.active_workspace_id)
        assert tab is not None
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)
        vp.trigger_stub_icon(_make_png(48, 48, (30, 220, 120)))

        win.right_popover.pin_btn.click()
        qapp.processEvents()
        pinned_with_icon = service.list_side_apps()[-1]
        expected_png = tmp_path / "favicons" / f"side_app_{pinned_with_icon.id}.png"
        assert expected_png.is_file()
        assert pinned_with_icon.favicon_path == str(expected_png)
        assert pinned_with_icon.icon_emoji == ""

        btn1 = win.right_popover.button_for(pinned_with_icon.id)
        assert btn1 is not None
        assert not btn1.icon().isNull()
        assert btn1.text() == ""
        assert "📌" not in btn1.text()
        assert pinned_with_icon.title in btn1.toolTip()
        assert pinned_with_icon.url in btn1.toolTip()

        # 2. Active tab WITHOUT cached favicon -> hostname monogram fallback (never 📌)
        service.open_tab(win.active_workspace_id, "https://docs.python.org/3/", "Python Docs")
        win._sync_active_workspace_ui(show_toast=False)
        win.right_popover.pin_btn.click()
        qapp.processEvents()
        pinned_no_icon = service.list_side_apps()[-1]
        assert pinned_no_icon.icon_emoji == ""
        assert pinned_no_icon.favicon_path == ""

        btn2 = win.right_popover.button_for(pinned_no_icon.id)
        assert btn2 is not None
        assert btn2.icon().isNull()
        assert btn2.text() == "DO"
        assert "📌" not in btn2.text()

        # 3. Live on_icon_changed on SidePane viewport updates DB + rail button icon
        assert isinstance(win.side_pane.viewport, StubViewport)
        win.side_pane.viewport.trigger_stub_icon(_make_png(32, 32, (255, 100, 30)))
        qapp.processEvents()

        refreshed = service.get_side_app(pinned_no_icon.id)
        expected_live_png = tmp_path / "favicons" / f"side_app_{pinned_no_icon.id}.png"
        assert refreshed is not None and refreshed.favicon_path == str(expected_live_png)
        assert expected_live_png.is_file()
        btn2_after = win.right_popover.button_for(pinned_no_icon.id)
        assert btn2_after is not None and not btn2_after.icon().isNull()
        assert btn2_after.text() == ""

        # 4. Unpin removes DB row, deletes favicon PNG, and closes active SidePane
        win.unpin_side_app(pinned_no_icon.id)
        qapp.processEvents()
        assert service.get_side_app(pinned_no_icon.id) is None
        assert not expected_live_png.exists()
        assert win.side_pane.isVisible() is False
        assert win.right_popover.isVisible() is False
    finally:
        win.close()
        db.close()


def test_frameless_nchittest_exempts_right_and_top_hover_bands() -> None:
    rect = QRect(100, 100, 1000, 800)
    right_exempt = (400, 600)  # middle 25% of 800px starting at y=100
    top_exempt = (450, 750)  # middle 30% of 1000px starting at x=100

    # Inside middle-right hover band -> exempt (no HTRIGHT resize hijack)
    assert handle_win32_nchittest(rect, 1098, 500, right_band_exempt=right_exempt) is None
    assert handle_win32_nchittest(rect, 1099, 400, right_band_exempt=right_exempt) is None
    assert handle_win32_nchittest(rect, 1094, 600, right_band_exempt=right_exempt) is None
    # Above/below band -> still HTRIGHT
    assert handle_win32_nchittest(rect, 1098, 300, right_band_exempt=right_exempt) == HTRIGHT
    assert handle_win32_nchittest(rect, 1098, 700, right_band_exempt=right_exempt) == HTRIGHT
    # Corners remain resizable
    assert handle_win32_nchittest(rect, 1098, 102, right_band_exempt=right_exempt) == HTTOPRIGHT
    assert handle_win32_nchittest(rect, 1098, 898, right_band_exempt=right_exempt) == HTBOTTOMRIGHT

    # Inside top-center hover band -> exempt (no HTTOP resize hijack)
    assert handle_win32_nchittest(rect, 600, 102, top_band_exempt=top_exempt) is None
    assert handle_win32_nchittest(rect, 450, 100, top_band_exempt=top_exempt) is None
    assert handle_win32_nchittest(rect, 750, 105, top_band_exempt=top_exempt) is None
    # Left/right of band -> still HTTOP
    assert handle_win32_nchittest(rect, 300, 102, top_band_exempt=top_exempt) == HTTOP
    assert handle_win32_nchittest(rect, 900, 102, top_band_exempt=top_exempt) == HTTOP
    # Corners remain resizable
    assert handle_win32_nchittest(rect, 102, 102, top_band_exempt=top_exempt) == HTTOPLEFT
    assert handle_win32_nchittest(rect, 1098, 102, top_band_exempt=top_exempt) == HTTOPRIGHT


def test_right_sidebar_rail_hover_dwell_opens_and_stays_open(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    clock = [0.0]

    def _factory(profile_key: str, is_ephemeral: bool, view_mode: str) -> ViewportProtocol:
        return StubViewport(profile_key, is_ephemeral=is_ephemeral, view_mode=view_mode)

    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=_factory,
        profile_manager=None,
        data_dir=tmp_path,
        clock_ms=lambda: clock[0],
    )
    win.resize(1280, 800)
    win.show()
    try:
        assert win.hasMouseTracking() is True
        assert win._root_frame.hasMouseTracking() is True
        assert win.focus_canvas.hasMouseTracking() is True

        # Hover middle-right rim -> enters dwell, opens after 220ms
        assert win.right_popover.isVisible() is False
        win.handle_pointer_sample(win.width() - 2.0, win.height() / 2.0, False)
        assert win.right_popover.isVisible() is False

        clock[0] = 225.0
        win._on_hover_tick()
        qapp.processEvents()
        assert win.right_popover.isVisible() is True

        # Move inside RightSideAppPopover -> remains open past exit grace
        center = win.right_popover.geometry().center()
        clock[0] = 300.0
        win.handle_pointer_sample(float(center.x()), float(center.y()), False)
        clock[0] = 900.0
        win._on_hover_tick()
        qapp.processEvents()
        assert win.right_popover.isVisible() is True
    finally:
        win.close()
        db.close()
