"""Offscreen UI tests for MainWindow, Overview Page, Side-App Popover/Pane, and invariants."""

from __future__ import annotations

import ast
from pathlib import Path

from PySide6.QtCore import Qt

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
        assert win.top_pill.parent() is win
        assert win.right_popover.parent() is win
        assert win.spotlight.parent() is win
        assert win.toast.parent() is win
        assert win.shield_toast.parent() is win
        assert win.web_memory_drawer.parent() is win
        assert win.ai_popover.parent() is win
        assert win.capture_popover.parent() is win
        assert win.command_palette.parent() is win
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
