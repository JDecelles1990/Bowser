"""Offscreen tests for Pass 8 createWindow routing, background tabs, and OAuth PopupDialog."""

from __future__ import annotations

from pathlib import Path

from src.core.shortcuts import ShortcutRegistry
from src.core.window_routing import DEFAULT_MAX_POPUPS, route_window_open
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_window(db: DatabaseManager, tmp_path: Path) -> MainWindow:
    service = BrowserService(BrowserRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
    )
    win.resize(1280, 800)
    win.show()
    return win


def test_route_window_open_policy_and_popup_cap() -> None:
    assert route_window_open("new_tab") == "OPEN_FOREGROUND_TAB"
    assert route_window_open("new_window") == "OPEN_FOREGROUND_TAB"
    assert route_window_open("background_tab") == "OPEN_BACKGROUND_TAB"
    assert route_window_open("popup_dialog", open_popup_count=0) == "OPEN_POPUP_DIALOG"
    assert (
        route_window_open("popup_dialog", open_popup_count=DEFAULT_MAX_POPUPS - 1)
        == "OPEN_POPUP_DIALOG"
    )
    assert (
        route_window_open("popup_dialog", open_popup_count=DEFAULT_MAX_POPUPS)
        == "DENY_POPUP_CAP"
    )


def test_foreground_background_tabs_and_popup_dialog_lifecycle(
    qapp, db: DatabaseManager, tmp_path: Path  # noqa: ANN001
) -> None:
    win = _make_window(db, tmp_path)
    try:
        ws = win.active_workspace()
        initial_tab = win.service.get_active_tab(ws.id)
        assert initial_tab is not None
        opener_vp = win.active_viewport()
        assert isinstance(opener_vp, StubViewport)

        # Background tab (middle-click / Ctrl+Click) keeps active tab unchanged
        opener_vp.trigger_stub_create_window("background_tab")
        qapp.processEvents()
        tabs_after_bg = win.service.list_tabs(ws.id)
        assert len(tabs_after_bg) == 2
        assert win.service.get_active_tab(ws.id).id == initial_tab.id
        assert tabs_after_bg[1].is_active is False
        assert tabs_after_bg[1].id in win.left_tab_rail.tile_ids

        # Foreground tab activates the new adjacent tab
        opener_vp.trigger_stub_create_window("new_tab")
        qapp.processEvents()
        tabs_after_fg = win.service.list_tabs(ws.id)
        assert len(tabs_after_fg) == 3
        active_now = win.service.get_active_tab(ws.id)
        assert active_now is not None and active_now.id != initial_tab.id

        # PopupDialog shares opener's exact profile_key
        opener_vp.trigger_stub_create_window("popup_dialog")
        qapp.processEvents()
        assert win.open_popup_count == 1
        popup = win._popup_dialogs[0]
        assert popup.opener_profile_key == ws.profile_key
        assert popup.viewport.profile_key() == ws.profile_key

        # Promote popup URL (↗) opens a workspace tab and closes popup
        popup.viewport.load_url("https://login.example.com/callback")
        popup.promote_btn.click()
        qapp.processEvents()
        assert win.open_popup_count == 0
        assert popup.is_disposed is True
        assert win.active_viewport().current_url() == "https://login.example.com/callback"

        # windowCloseRequested closes & disposes popup automatically
        opener_vp.trigger_stub_create_window("popup_dialog")
        qapp.processEvents()
        assert win.open_popup_count == 1
        popup2 = win._popup_dialogs[0]
        assert isinstance(popup2.viewport, StubViewport)
        popup2.viewport.trigger_stub_window_close()
        qapp.processEvents()
        assert win.open_popup_count == 0
        assert popup2.is_disposed is True

        # Popup cap enforced at DEFAULT_MAX_POPUPS (6)
        for _ in range(DEFAULT_MAX_POPUPS + 2):
            opener_vp.trigger_stub_create_window("popup_dialog")
        qapp.processEvents()
        assert win.open_popup_count == DEFAULT_MAX_POPUPS
    finally:
        win.close()
    assert win.open_popup_count == 0
