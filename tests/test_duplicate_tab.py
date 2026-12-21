"""Offscreen tests for Ctrl+T active tab duplication and SpotlightUrlBar caret focus."""

from __future__ import annotations

from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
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


def test_duplicate_active_tab_inserts_adjacent_and_prefers_live_url(
    service: BrowserService,
) -> None:
    work = service.list_workspaces("persistent")[0]
    t1 = service.list_tabs(work.id)[0]
    t2 = service.open_tab(work.id, "https://middle.example.com", "Middle")
    t3 = service.open_tab(work.id, "https://end.example.com", "End")

    # Activate the middle tab so duplication must insert between t2 and t3.
    service.activate_tab(work.id, t2.id)
    dup = service.duplicate_active_tab(
        work.id,
        live_url="https://live.example.com/path?a=1",
        live_title="Live Page",
    )

    ordered = service.list_tabs(work.id)
    assert [t.id for t in ordered] == [t1.id, t2.id, dup.id, t3.id]
    assert [t.sort_order for t in ordered] == [0, 1, 2, 3]
    assert dup.is_active is True
    assert dup.url == "https://live.example.com/path?a=1"
    assert dup.title == "Live Page"


def test_ctrl_t_duplicates_live_url_places_caret_and_handles_esc_and_enter(
    qapp, service: BrowserService  # noqa: ANN001
) -> None:
    win = _make_window(service)
    try:
        work = win.active_workspace()
        source_tab = service.get_active_tab(work.id)
        assert source_tab is not None
        url = "https://docs.python.org/3/library/sqlite3.html"
        win._on_spotlight_submitted(url)
        # Switch to Overview first to verify Ctrl+T returns to Focus Canvas.
        win.set_overview_visible(True)
        assert win.stack.currentIndex() == 1

        win.handle_action("new_tab")
        qapp.processEvents()

        tabs = service.list_tabs(work.id)
        assert len(tabs) == 2
        assert tabs[0].id == source_tab.id
        dup = tabs[1]
        assert dup.is_active is True
        assert dup.url == url
        assert win.stack.currentIndex() == 0

        dup_vp = win.active_viewport()
        assert dup_vp is not None and dup_vp.current_url() == url

        assert win.spotlight.isVisible() is True
        assert win.spotlight.input.text() == url
        assert win.spotlight.input.selectedText() == ""
        assert win.spotlight.input.cursorPosition() == len(url)
        assert win.spotlight.input.hasFocus() is True

        # Esc dismisses Spotlight while keeping the duplicated tab active.
        win.handle_action("dismiss_overlay")
        assert win.spotlight.isVisible() is False
        assert service.get_active_tab(work.id).id == dup.id

        # Submitting a URL navigates the duplicated tab cleanly.
        win._on_spotlight_submitted("https://pytest.org")
        assert win.active_viewport().current_url() == "https://pytest.org"
        assert service.get_active_tab(work.id).id == dup.id
        assert service.get_active_tab(work.id).url == "https://pytest.org"
    finally:
        win.close()


def test_ctrl_t_on_blank_tab_and_ctrl_l_select_all_preserved(
    qapp, service: BrowserService  # noqa: ANN001
) -> None:
    win = _make_window(service)
    try:
        work = win.active_workspace()
        blank_tab = service.open_tab(work.id, "about:blank", "New Tab")
        win._sync_active_workspace_ui(show_toast=False)
        assert service.get_active_tab(work.id).id == blank_tab.id
        assert service.get_active_tab(work.id).url == "about:blank"

        before_count = len(service.list_tabs(work.id))
        win.handle_action("new_tab")
        qapp.processEvents()

        tabs = service.list_tabs(work.id)
        assert len(tabs) == before_count + 1
        assert tabs[-1].is_active is True
        assert tabs[-1].url == "about:blank"
        assert win.spotlight.isVisible() is True
        assert win.spotlight.input.text() == ""
        assert win.spotlight.input.selectedText() == ""
        assert win.spotlight.input.cursorPosition() == 0
        assert win.spotlight.input.hasFocus() is True

        # Ctrl+L (focus_url_bar) still selects the entire URL.
        target = "https://example.org/docs"
        win._on_spotlight_submitted(target)
        win.handle_action("focus_url_bar")
        assert win.spotlight.isVisible() is True
        assert win.spotlight.input.text() == target
        assert win.spotlight.input.selectedText() == target
    finally:
        win.close()
