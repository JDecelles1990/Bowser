"""Offscreen tests for Middle-Down Proximity Auto-Scroll Hover Rail."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect

from src.core.autoscroll import AutoScrollConfig, AutoScrollController, AutoScrollState
from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.frameless_win32 import (
    HTBOTTOM,
    HTBOTTOMLEFT,
    HTBOTTOMRIGHT,
    handle_win32_nchittest,
)
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_autoscroll_geometry_dwell_quadratic_curve_and_instant_stop() -> None:
    ctrl = AutoScrollController(AutoScrollConfig())
    w, h = 1000.0, 800.0

    # Middle 30% of 1000px is [350, 650], bottom 6px is [794, 800]
    assert ctrl.is_in_trigger_zone(500.0, 798.0, w, h) is True
    assert ctrl.is_in_trigger_zone(349.0, 798.0, w, h) is False
    assert ctrl.is_in_trigger_zone(651.0, 798.0, w, h) is False
    assert ctrl.is_in_trigger_zone(500.0, 793.0, w, h) is False

    # Drag suppression prevents dwelling
    assert ctrl.on_pointer(500.0, 798.0, w, h, 0.0, mouse_pressed=True) == AutoScrollState.IDLE
    assert ctrl.tick(500.0) == AutoScrollState.IDLE

    # 180ms dwell transitions IDLE -> DWELLING -> ACTIVE
    assert ctrl.on_pointer(500.0, 798.0, w, h, 100.0) == AutoScrollState.DWELLING
    assert ctrl.tick(279.0) == AutoScrollState.DWELLING
    assert ctrl.tick(280.0) == AutoScrollState.ACTIVE
    assert ctrl.is_scrolling is True

    # Active rail geometry: 300px wide (30% of 1000, within 220..420), 52px tall
    rx, ry, rw, rh = ctrl.rail_rect(w, h)
    assert (rx, ry, rw, rh) == (350.0, 748.0, 300.0, 52.0)

    # Top 6px deadband [748..754] produces 0 px/s
    p_dead, v_dead = ctrl.compute_proximity_and_speed(754.0, h)
    assert p_dead == 0.0 and v_dead == 0.0

    # Quadratic monotonic acceleration toward bottom pixel
    active_top = 754.0
    span = 800.0 - active_top
    p2, v2 = ctrl.compute_proximity_and_speed(active_top + span * 0.2, h)
    p6, v6 = ctrl.compute_proximity_and_speed(active_top + span * 0.6, h)
    p10, v10 = ctrl.compute_proximity_and_speed(800.0, h)
    assert p2 < p6 < p10 == 1.0
    assert v2 < v6 < v10 == ctrl.config.max_speed

    # Instant 0ms stop on leaving rail bounds
    assert ctrl.on_pointer(500.0, 500.0, w, h, 400.0) == AutoScrollState.COOLING_DOWN
    assert ctrl.speed_px_per_sec == 0.0
    assert ctrl.is_scrolling is False
    assert ctrl.tick(649.0) == AutoScrollState.COOLING_DOWN
    assert ctrl.tick(650.0) == AutoScrollState.IDLE

    # Window leave (-1, -1) also stops immediately
    ctrl.on_pointer(500.0, 798.0, w, h, 700.0)
    ctrl.tick(900.0)
    assert ctrl.state == AutoScrollState.ACTIVE
    assert ctrl.on_pointer(-1.0, -1.0, w, h, 950.0) == AutoScrollState.COOLING_DOWN
    assert ctrl.speed_px_per_sec == 0.0


def test_main_window_autoscroll_scroll_by_and_suppression(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db = DatabaseManager(tmp_path / "as.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    service = BrowserService(BrowserRepository(db))
    clock = [1000.0]

    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        clock_ms=lambda: clock[0],
    )
    win.resize(1000, 800)
    win.show()
    try:
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)

        # Enter bottom-center hotspot and complete 180ms dwell
        win.handle_pointer_sample(500.0, 798.0, False)
        clock[0] = 1200.0
        win._on_hover_tick()
        assert win.autoscroll_ctrl.state == AutoScrollState.ACTIVE
        assert win.autoscroll_rail.isVisible() is True

        # Advance 16ms tick -> StubViewport.scroll_by called with positive dy
        win._on_autoscroll_tick()
        clock[0] = 1216.0
        win._on_autoscroll_tick()
        assert vp.scroll_y > 0.0
        assert len(vp.scroll_calls) >= 1

        # Opening DownloadsDrawer suppresses auto-scroll immediately
        win.handle_action("toggle_downloads")
        assert win.downloads_drawer.isVisible() is True
        assert win.autoscroll_ctrl.state == AutoScrollState.IDLE
        assert win.autoscroll_rail.isVisible() is False

        # Overview suppresses bottom nub & rail too
        win.handle_action("dismiss_overlay")
        win.set_overview_visible(True)
        assert win.bottom_nub.isVisible() is False
        assert win.autoscroll_rail.isVisible() is False
    finally:
        win.close()
        db.close()


def test_frameless_bottom_band_exempt_preserves_sides_and_corners() -> None:
    rect = QRect(100, 100, 1000, 800)
    exempt = (450, 750)

    # Inside middle-down exempt band -> None so Qt gets MouseMove down to bottom pixel
    assert handle_win32_nchittest(rect, 600, 898, bottom_band_exempt=exempt) is None
    assert handle_win32_nchittest(rect, 450, 899, bottom_band_exempt=exempt) is None

    # Left/right of band -> still HTBOTTOM
    assert handle_win32_nchittest(rect, 250, 898, bottom_band_exempt=exempt) == HTBOTTOM
    assert handle_win32_nchittest(rect, 900, 898, bottom_band_exempt=exempt) == HTBOTTOM

    # Corners unaffected
    assert handle_win32_nchittest(rect, 102, 898, bottom_band_exempt=exempt) == HTBOTTOMLEFT
    assert handle_win32_nchittest(rect, 1098, 898, bottom_band_exempt=exempt) == HTBOTTOMRIGHT
