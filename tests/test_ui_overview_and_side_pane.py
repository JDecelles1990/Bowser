"""Offscreen UI tests for MainWindow, Overview Page, Side-App Popover/Pane, and invariants."""

from __future__ import annotations

import ast
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from src import BRAND_DISPLAY
from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
from src.ui.overview_page import WorkspaceColumn
from src.ui.stub_viewport import StubViewport


def _make_window(service: BrowserService) -> MainWindow:
    registry = ShortcutRegistry()

    def _factory(profile_key: str, is_ephemeral: bool, view_mode: str) -> ViewportProtocol:
        return StubViewport(profile_key, is_ephemeral=is_ephemeral, view_mode=view_mode)

    win = MainWindow(
        service=service,
        shortcut_registry=registry,
        viewport_factory=_factory,
        profile_manager=None,
    )
    win.show()
    return win


def test_main_window_chrome_and_overlay_parenting(qapp, service: BrowserService) -> None:  # noqa: ANN001
    win = _make_window(service)
    try:
        assert win.windowTitle() == "Bowser"
        assert BRAND_DISPLAY == "Bowser"
        assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)

        # All overlays are direct children of MainWindow, never inside QStackedWidget or viewport
        assert win.top_drag_bar.parent() is win
        assert win.top_pill.parent() is win
        assert win.right_popover.parent() is win
        assert win.left_nub.parent() is win
        assert win.left_tab_rail.parent() is win
        assert win.tab_preview_card.parent() is win
        assert win.spotlight.parent() is win
        assert win.toast.parent() is win
        assert win.shield_toast.parent() is win
        assert win.web_memory_drawer.parent() is win
        assert win.ai_popover.parent() is win
        assert win.selection_quick_pill.parent() is win
        assert win.capture_popover.parent() is win
        assert win.command_palette.parent() is win
        assert win.permission_banner.parent() is win
        assert win.find_bar.parent() is win
        assert win.downloads_drawer.parent() is win
        assert win.autoscroll_rail.parent() is win
        assert win.bottom_nub.parent() is win
        assert win.top_pill.downloads_btn.text() == "📥"
        assert win.stack.indexOf(win.settings_page) == 2
        assert win.top_pill.settings_btn.text() == "⚙️"
        assert win.top_pill.overview_btn.text() == "⊞"
        assert "Work ·" in win.top_pill.url_btn.text()
    finally:
        win.close()


def test_overview_filtering_promote_and_archive(qapp, service: BrowserService) -> None:  # noqa: ANN001
    win = _make_window(service)
    try:
        win.handle_action("toggle_overview")
        assert win.stack.currentIndex() == 1

        # Create ephemeral task via Alt+N action
        win.handle_action("new_ephemeral_workspace")
        assert win.active_workspace().kind == "ephemeral"

        win.set_overview_visible(True)
        # Filter by 'Lab' -> only Lab column remains
        win.overview_page.filter_input.setText("Lab")
        columns = win.overview_page.findChildren(WorkspaceColumn)
        assert [c.workspace.name for c in columns] == ["Lab"]

        # Clear filter -> all 3 persistent columns visible
        win.overview_page.filter_input.setText("")
        columns = win.overview_page.findChildren(WorkspaceColumn)
        assert len(columns) == 3

        # Create another ephemeral workspace and promote one, archive the other
        ephem_promote = service.create_ephemeral_workspace("Promote Target")
        ephem_archive = service.create_ephemeral_workspace("Archive Target", "https://example.org")

        win._on_overview_promote(ephem_promote.id)
        promoted = service.get_workspace(ephem_promote.id)
        assert promoted is not None and promoted.kind == "persistent"

        win._on_overview_archive(ephem_archive.id)
        assert service.get_workspace(ephem_archive.id) is None
        missions = service.list_archived_missions()
        assert any(m.name == "Archive Target" for m in missions)
    finally:
        win.close()


def test_side_app_popover_pin_mode_toggle_and_dock_float(qapp, service: BrowserService) -> None:  # noqa: ANN001
    win = _make_window(service)
    try:
        # Navigate active tab to a distinct URL and pin via RightSideAppPopover '+'
        win._on_spotlight_submitted("https://example.org/docs")
        initial_count = len(service.list_side_apps())
        win.right_popover.pin_btn.click()

        apps = service.list_side_apps()
        assert len(apps) == initial_count + 1
        pinned = apps[-1]
        assert pinned.url == "https://example.org/docs"
        assert pinned.view_mode == "mobile"

        assert win.side_pane.isVisible() is True
        assert win.side_pane.viewport is not None
        assert win.side_pane.viewport.profile_key() == "side_app_mobile"

        # Toggle Mobile -> Desktop via SidePane header button
        win.side_pane.mode_btn.click()
        persisted = service.get_side_app(pinned.id)
        assert persisted is not None and persisted.view_mode == "desktop"
        assert win.side_pane.viewport is not None
        assert win.side_pane.viewport.profile_key() == "side_app_desktop"
        assert win.side_pane.mode_btn.text() == "🖥️"

        # Toggle Docked -> Floating via '📌'
        assert win.side_pane.is_floating is False
        win.side_pane.dock_btn.click()
        assert win.side_pane.is_floating is True
        assert win.side_pane.parent() is win

        # Toggle Floating -> Docked back into Focus Canvas QSplitter
        win.side_pane.dock_btn.click()
        assert win.side_pane.is_floating is False
        assert win.focus_splitter.indexOf(win.side_pane) != -1

        # Alt+R toggles Side Pane visibility; Alt+S toggles Split View stub cleanly
        win.handle_action("toggle_side_pane")
        assert win.side_pane.isVisible() is False
        win.handle_action("toggle_side_pane")
        assert win.side_pane.isVisible() is True

        win.handle_action("toggle_split_view")
        assert win._split_view_enabled is True
    finally:
        win.close()


def test_workspace_switch_hibernate_and_tab_shortcuts(qapp, service: BrowserService) -> None:  # noqa: ANN001
    win = _make_window(service)
    try:
        # Switch to workspace 2 (Lab)
        win.handle_action("switch_workspace_2")
        assert win.active_workspace().name == "Lab"
        assert win.active_workspace().accent_hex == "#A855F7"

        # Open a second tab, cycle, jump, close, reopen
        win.handle_action("new_tab")
        win._on_spotlight_submitted("https://pytest.org")
        tabs = service.list_tabs(win.active_workspace_id)
        assert len(tabs) == 2

        win.handle_action("prev_tab")
        assert service.get_active_tab(win.active_workspace_id).id == tabs[0].id
        win.handle_action("jump_tab_2")
        assert service.get_active_tab(win.active_workspace_id).id == tabs[1].id

        # Hibernate disposes workspace viewports cleanly and sets flag
        win.handle_action("hibernate_workspace")
        assert win.active_workspace().is_hibernated is True
        assert all(t.id not in win._tab_viewports for t in tabs)
    finally:
        win.close()


def test_top_drag_bar_moves_window_double_clicks_and_preserves_hover(
    qapp, service: BrowserService  # noqa: ANN001
) -> None:
    clock = [0.0]
    registry = ShortcutRegistry()

    def _factory(profile_key: str, is_ephemeral: bool, view_mode: str) -> ViewportProtocol:
        return StubViewport(profile_key, is_ephemeral=is_ephemeral, view_mode=view_mode)

    win = MainWindow(
        service=service,
        shortcut_registry=registry,
        viewport_factory=_factory,
        profile_manager=None,
        clock_ms=lambda: clock[0],
    )
    win.resize(1200, 800)
    win.move(100, 100)
    win.show()
    qapp.processEvents()
    try:
        bar = win.top_drag_bar
        assert win.top_pill.isVisible() is False
        assert bar.isVisible() is True
        assert bar.hasMouseTracking() is True
        assert bar.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert bar.height() == 14

        # Overview and Settings expand drag bar across empty header strip
        win.set_overview_visible(True)
        qapp.processEvents()
        assert bar.isVisible() is True
        assert bar.height() == 48
        win.set_settings_visible(True)
        qapp.processEvents()
        assert bar.isVisible() is True
        assert bar.height() == 48
        win.set_settings_visible(False)
        qapp.processEvents()
        assert bar.height() == 14

        # Dragging TopWindowDragBar moves the window even when TopGlassPill is hidden
        start_pos = win.pos()
        press_global = QPointF(float(start_pos.x() + 180), float(start_pos.y() + 8))
        move_global = QPointF(press_global.x() + 60, press_global.y() + 45)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(180, 6),
            press_global,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(240, 51),
            move_global,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(240, 51),
            move_global,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mousePressEvent(press)
        bar.mouseMoveEvent(move)
        bar.mouseReleaseEvent(release)
        qapp.processEvents()
        assert win.pos().x() == start_pos.x() + 60
        assert win.pos().y() == start_pos.y() + 45

        # Hovering top-center rim still reveals TopGlassPill after 220ms dwell
        win.handle_pointer_sample(win.width() / 2.0, 2.0, False)
        clock[0] = 225.0
        win._on_hover_tick()
        qapp.processEvents()
        assert win.top_pill.isVisible() is True

        # Double-clicking TopWindowDragBar toggles maximize/restore
        dbl = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(180, 6),
            press_global,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        bar.mouseDoubleClickEvent(dbl)
        qapp.processEvents()
        assert win.isMaximized() is True
        bar.mouseDoubleClickEvent(dbl)
        qapp.processEvents()
        assert win.isMaximized() is False
    finally:
        win.close()


def test_win32_snap_styles_and_nccalcsize_helpers(qapp, service: BrowserService) -> None:  # noqa: ANN001
    from src.ui.frameless_win32 import (
        WS_CAPTION,
        WS_MAXIMIZEBOX,
        WS_MINIMIZEBOX,
        WS_POPUP,
        WS_SYSMENU,
        WS_THICKFRAME,
        compute_snap_window_style,
        enable_win32_snap_styles,
        process_nccalcsize_event,
    )

    # Default Qt frameless style observed on Windows 11 (WS_POPUP set, no thickframe/caption)
    updated = compute_snap_window_style(0x960B0000)
    assert updated & WS_POPUP == 0
    for required in (WS_CAPTION, WS_THICKFRAME, WS_SYSMENU, WS_MINIMIZEBOX, WS_MAXIMIZEBOX):
        assert updated & required == required
    assert updated == 0x16CF0000
    assert compute_snap_window_style(updated) == updated

    win = _make_window(service)
    try:
        # Must safely skip Win32 calls under QT_QPA_PLATFORM=offscreen
        assert enable_win32_snap_styles(win) is False
        assert process_nccalcsize_event(win, b"other_msg", 0) == (False, 0)
    finally:
        win.close()


def test_top_pill_opacity_slider_range_persistence_and_hover_lock(
    qapp, service: BrowserService  # noqa: ANN001
) -> None:
    from src.core.hover import HoverState

    win = _make_window(service)
    try:
        slider = win.top_pill.opacity_slider
        assert slider.minimum() == 50
        assert slider.maximum() == 100
        assert slider.value() == 100
        assert slider.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert "100%" in slider.toolTip()

        # Adjusting slider applies window opacity, updates tooltip, and persists
        slider.setValue(70)
        qapp.processEvents()
        assert abs(win.windowOpacity() - 0.70) < 0.02
        assert "70%" in slider.toolTip()
        assert win.settings_service.get_window_opacity_percent() == 70

        # Clamping bounds [50, 100]
        assert win.set_window_opacity_percent(10) == 50
        assert abs(win.windowOpacity() - 0.50) < 0.02
        assert win.set_window_opacity_percent(150) == 100
        assert abs(win.windowOpacity() - 1.00) < 0.02

        # Save 70% and verify a new MainWindow restores it on startup
        win.set_window_opacity_percent(70, persist=True)

        # Hover focus lock during slider drag
        win.top_hover.on_pointer(win.width() / 2.0, 2.0, float(win.width()), float(win.height()), 0.0)
        win.top_hover.tick(250.0)
        assert win.top_hover.state == HoverState.VISIBLE
        slider.sliderPressed.emit()
        assert win.top_hover.state == HoverState.FOCUS_LOCKED
        slider.sliderReleased.emit()
        assert win.top_hover.state == HoverState.VISIBLE
    finally:
        win.close()

    reopened = _make_window(service)
    try:
        assert reopened.top_pill.opacity_slider.value() == 70
        assert abs(reopened.windowOpacity() - 0.70) < 0.02
        assert "70%" in reopened.top_pill.opacity_slider.toolTip()
    finally:
        reopened.close()


def test_architectural_layering_invariants() -> None:
    """Verify strict layering: no sqlite3 in src/ui or src/core, no QtWebEngine in src/core, no QShortcut."""
    src_root = Path("src")
    for py_file in src_root.rglob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.as_posix()

        assert "QShortcut" not in source, f"QShortcut found in {rel}"

        imported_modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.append(node.module)

        if rel.startswith("src/core/"):
            for mod in imported_modules:
                assert not mod.startswith("sqlite3"), f"sqlite3 imported in {rel}"
                assert not mod.startswith("PySide6"), f"PySide6 imported in {rel}"
                assert "QtWebEngine" not in mod, f"QtWebEngine imported in {rel}"

        if rel.startswith("src/ui/"):
            for mod in imported_modules:
                assert not mod.startswith("sqlite3"), f"sqlite3 imported in {rel}"
