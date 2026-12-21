"""Offscreen tests for Pass 8 tab audio controls, F12 DevTools, Ctrl+P PDF, and Ctrl+Alt+E."""

from __future__ import annotations

from pathlib import Path

from src.core.shortcuts import ShortcutRegistry
from src.core.uri_router import is_safe_external_url
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
from src.ui.overview_page import TabCard
from src.ui.stub_viewport import StubViewport


def _make_window(
    db: DatabaseManager,
    tmp_path: Path,
    launched: list[str] | None = None,
) -> MainWindow:
    service = BrowserService(BrowserRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        external_url_launcher=(lambda u: (launched.append(u) or True)) if launched is not None else None,
        capture_debounce_ms=60_000,
    )
    win.downloads_service._default_dir_override = tmp_path / "downloads"
    win.resize(1280, 800)
    win.show()
    return win


def test_tab_audio_indicators_active_and_background_mute(
    qapp, db: DatabaseManager, tmp_path: Path  # noqa: ANN001
) -> None:
    win = _make_window(db, tmp_path)
    try:
        ws = win.active_workspace()
        t1 = win.service.get_active_tab(ws.id)
        assert t1 is not None
        t2 = win.service.open_tab(ws.id, "https://music.example.com", "Music", activate=False)
        vp1 = win._tab_viewports[t1.id]
        vp2 = win._ensure_tab_viewport(ws, t2.id, t2.url)
        assert isinstance(vp1, StubViewport) and isinstance(vp2, StubViewport)

        vp1.trigger_stub_audible(True)
        vp2.trigger_stub_audible(True)
        qapp.processEvents()

        # LeftTabRail shows 🔊 audio badge
        tile2 = win.left_tab_rail.tile(t2.id)
        assert tile2 is not None
        assert tile2.audio_badge.text() == "🔊"

        # Alt+Shift+M mutes background tabs without muting active tab
        win.handle_action("mute_background_tabs")
        qapp.processEvents()
        assert vp1.is_muted() is False
        assert vp2.is_muted() is True
        assert win.left_tab_rail.tile(t2.id).audio_badge.text() == "🔇"

        # TabPreviewCard clickable mute button unmutes t2
        win.show_tab_preview(t2.id)
        qapp.processEvents()
        assert win.tab_preview_card.mute_btn.isVisible() is True
        assert win.tab_preview_card.mute_btn.text() == "🔇"
        win.tab_preview_card.mute_btn.click()
        qapp.processEvents()
        assert vp2.is_muted() is False

        # Alt+M toggles active tab mute
        win.handle_action("toggle_mute_active_tab")
        qapp.processEvents()
        assert vp1.is_muted() is True

        # OverviewPage TabCard renders audio toggle badge
        win.set_overview_visible(True)
        qapp.processEvents()
        cards = [c for c in win.overview_page.findChildren(TabCard) if c.tab.id == t1.id]
        assert cards
        assert cards[0].mute_btn.isVisible() is True
        assert cards[0].mute_btn.text() == "🔇"
        cards[0].mute_btn.click()
        qapp.processEvents()
        assert vp1.is_muted() is False
    finally:
        win.close()


def test_devtools_print_to_pdf_and_system_browser_escape_hatch(
    qapp, db: DatabaseManager, tmp_path: Path  # noqa: ANN001
) -> None:
    launched: list[str] = []
    win = _make_window(db, tmp_path, launched=launched)
    try:
        ws = win.active_workspace()
        t1 = win.service.get_active_tab(ws.id)
        assert t1 is not None
        vp1 = win.active_viewport()
        assert isinstance(vp1, StubViewport)
        vp1.load_url("https://docs.example.com/guide")
        qapp.processEvents()

        # F12 DevTools opens, rebinds on tab switch, and detaches on close
        win.handle_action("toggle_devtools")
        qapp.processEvents()
        dt = win.devtools_window
        assert dt is not None and dt.isVisible() is True
        assert dt.is_attached is True
        assert dt.bound_url == "https://docs.example.com/guide"

        t2 = win.service.open_tab(ws.id, "https://api.example.com/spec", "API Spec")
        win._sync_active_workspace_ui(show_toast=False)
        qapp.processEvents()
        assert dt.bound_url == "https://api.example.com/spec"

        win.handle_action("toggle_devtools")
        qapp.processEvents()
        assert dt.isVisible() is False
        assert dt.is_attached is False

        # Ctrl+P Print-to-PDF creates deduplicated PDFs and logs in DownloadsService
        pdf1 = win.print_active_tab_to_pdf()
        pdf2 = win.print_active_tab_to_pdf()
        qapp.processEvents()
        assert pdf1 is not None and pdf1.is_file()
        assert pdf2 is not None and pdf2.is_file()
        assert pdf1 != pdf2
        assert pdf1.read_bytes().startswith(b"%PDF-1.4")
        assert len(win.downloads_service.repo.list_recent()) == 2

        # Ephemeral workspace Print-to-PDF writes file but skips SQLite persistence
        eph_ws = win.service.create_ephemeral_workspace("Secret Task", "https://secret.example.com")
        win.switch_workspace(eph_ws.id, show_toast=False)
        qapp.processEvents()
        eph_pdf = win.print_active_tab_to_pdf()
        qapp.processEvents()
        assert eph_pdf is not None and eph_pdf.is_file()
        assert len(win.downloads_service.repo.list_recent()) == 2
        assert any(r.is_ephemeral for r in win.downloads_service.list_downloads())

        # Ctrl+Alt+E validates http/https strictly
        assert is_safe_external_url("https://example.com/path") is True
        assert is_safe_external_url("http://localhost:8000") is True
        for unsafe in ("", "about:blank", "chrome://gpu", "file:///C:/Windows", "javascript:alert(1)"):
            assert is_safe_external_url(unsafe) is False

        win.active_viewport().load_url("javascript:alert(1)")
        assert win.open_in_system_browser() is False
        assert launched == []

        win.active_viewport().load_url("https://example.org/hello")
        assert win.open_in_system_browser() is True
        assert launched == ["https://example.org/hello"]
    finally:
        win.close()
