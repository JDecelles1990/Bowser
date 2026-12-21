"""Offscreen tests for Pass 4: Migration 4, ThumbnailService, LeftTabRail, TabPreviewCard, and hit-testing."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.browser_service import BrowserService
from src.services.thumbnail_service import (
    FAVICON_SIZE,
    THUMB_SIZE,
    ThumbnailService,
    encode_favicon,
    encode_thumbnail,
)
from src.services.web_memory_service import WebMemoryService
from src.ui.frameless_win32 import (
    HTBOTTOMLEFT,
    HTLEFT,
    HTTOPLEFT,
    handle_win32_nchittest,
)
from src.ui.left_tab_rail import LeftTabRail, TabPreviewCard
from src.ui.main_window import MainWindow
from src.ui.overview_page import TabCard
from src.ui.stub_viewport import StubViewport


def _make_png(width: int, height: int, color: tuple[int, int, int] = (20, 180, 220)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_service_and_db(tmp_path: Path) -> tuple[DatabaseManager, BrowserService]:
    db = DatabaseManager(tmp_path / "bowser.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    repo = BrowserRepository(db)
    return db, BrowserService(repo)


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
        tab_preview_delay_ms=0,
    )
    win.show()
    return win


def test_migration_004_idempotent_and_preexisting_column(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "mig4.db")
    try:
        assert 4 in apply_migrations(db)
        assert apply_migrations(db) == []
        seed_defaults_if_empty(db)
        repo = BrowserRepository(db)
        ws = repo.list_workspaces("persistent")[0]
        tab = repo.list_tabs(ws.id)[0]
        assert tab.favicon_path == ""
        updated = repo.update_tab(tab.id, favicon_path="C:/fake/tab_1.png")
        assert updated is not None and updated.favicon_path == "C:/fake/tab_1.png"
        cleared = repo.update_tab(tab.id, favicon_path="")
        assert cleared is not None and cleared.favicon_path == ""
    finally:
        db.close()

    # Simulate DB where favicon_path already exists before migration 4 executes.
    db2 = DatabaseManager(tmp_path / "mig4_existing.db")
    try:
        apply_migrations(db2)
        with db2.transaction() as tx:
            tx.execute("DELETE FROM schema_migrations WHERE version = 4")
        assert apply_migrations(db2) == [4]
    finally:
        db2.close()


def test_thumbnail_service_encoding_persistence_privacy_and_cleanup(tmp_path: Path) -> None:
    db, service = _make_service_and_db(tmp_path)
    try:
        mem_service = WebMemoryService(WebMemoryRepository(db))
        thumb_svc = ThumbnailService(
            service.repo,
            tmp_path,
            is_private=lambda url, eph: mem_service.is_excluded(url, is_ephemeral=eph)[0],
        )

        # Verify exact 320x180 JPEG and 32x32 PNG outputs (including non-16:9 crop)
        tall_png = _make_png(400, 800, (10, 120, 250))
        jpeg = encode_thumbnail(tall_png)
        with Image.open(BytesIO(jpeg)) as out:
            assert out.format == "JPEG"
            assert out.size == THUMB_SIZE

        icon = encode_favicon(_make_png(64, 64, (250, 90, 20)))
        with Image.open(BytesIO(icon)) as out_icon:
            assert out_icon.format == "PNG"
            assert out_icon.size == (FAVICON_SIZE, FAVICON_SIZE)

        # Persistent non-private tab persists to disk and DB
        work = service.list_workspaces("persistent")[0]
        docs_tab = service.open_tab(work.id, "https://docs.python.org/3/", "Python Docs")
        assert thumb_svc.store_thumbnail(docs_tab.id, _make_png(800, 600)) is True
        expected_jpg = tmp_path / "thumbnails" / f"tab_{docs_tab.id}.jpg"
        assert expected_jpg.is_file()
        refreshed = service.repo.get_tab(docs_tab.id)
        assert refreshed is not None and refreshed.thumbnail_path == str(expected_jpg)
        assert thumb_svc.get_thumbnail_bytes(docs_tab.id) == expected_jpg.read_bytes()

        # Favicons persist for persistent non-private tab
        assert thumb_svc.store_favicon(docs_tab.id, _make_png(48, 48)) is True
        expected_icon = tmp_path / "favicons" / f"tab_{docs_tab.id}.png"
        assert expected_icon.is_file()
        refreshed = service.repo.get_tab(docs_tab.id)
        assert refreshed is not None and refreshed.favicon_path == str(expected_icon)

        # Ephemeral workspace tab stays strictly IN MEMORY (zero files on disk)
        ephem = service.create_ephemeral_workspace("Temp Task", "https://example.org/task")
        ephem_tab = service.list_tabs(ephem.id)[0]
        assert thumb_svc.store_thumbnail(ephem_tab.id, _make_png(640, 360)) is True
        assert thumb_svc.store_favicon(ephem_tab.id, _make_png(32, 32)) is True
        assert not (tmp_path / "thumbnails" / f"tab_{ephem_tab.id}.jpg").exists()
        assert not (tmp_path / "favicons" / f"tab_{ephem_tab.id}.png").exists()
        assert thumb_svc.get_thumbnail_bytes(ephem_tab.id) is not None
        assert thumb_svc.get_favicon_bytes(ephem_tab.id) is not None

        # Excluded domain (login/SSO) in persistent workspace stays strictly IN MEMORY
        sso_tab = service.open_tab(
            work.id,
            "https://login.microsoftonline.com/common/oauth2/authorize",
            "Sign in",
        )
        assert thumb_svc.store_thumbnail(sso_tab.id, _make_png(640, 360)) is True
        assert not (tmp_path / "thumbnails" / f"tab_{sso_tab.id}.jpg").exists()
        assert service.repo.get_tab(sso_tab.id).thumbnail_path is None
        assert thumb_svc.get_thumbnail_bytes(sso_tab.id) is not None

        # Orphan purge deletes stale files for closed/non-existent or ephemeral tabs
        orphan_jpg = tmp_path / "thumbnails" / "tab_999999.jpg"
        orphan_jpg.write_bytes(jpeg)
        ephem_stray = tmp_path / "thumbnails" / f"tab_{ephem_tab.id}.jpg"
        ephem_stray.write_bytes(jpeg)
        removed = thumb_svc.purge_orphans()
        assert removed == 2
        assert not orphan_jpg.exists()
        assert not ephem_stray.exists()
        assert expected_jpg.is_file()

        # discard_workspace clears ephemeral memory cache before archive
        thumb_svc.discard_workspace(ephem.id)
        assert thumb_svc.get_thumbnail_bytes(ephem_tab.id) is None
        assert thumb_svc.get_favicon_bytes(ephem_tab.id) is None

        # discard_tab deletes persistent files & clears DB path
        thumb_svc.discard_tab(docs_tab.id)
        assert not expected_jpg.exists()
        assert not expected_icon.exists()
        cleared = service.repo.get_tab(docs_tab.id)
        assert cleared is not None and cleared.thumbnail_path is None and cleared.favicon_path == ""
    finally:
        db.close()


def test_left_tab_rail_tiles_scroll_switch_middle_close_and_buttons(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        work = win.active_workspace()
        for i in range(14):
            service.open_tab(work.id, f"https://example{i}.com", f"Site {i}")
        tabs = service.list_tabs(work.id)
        assert len(tabs) == 15

        # Show rail via deterministic pointer sample + dwell
        win.resize(1280, 800)
        win.handle_pointer_sample(2.0, 400.0, False)
        win.left_hover.tick(win._clock_ms() + 250.0)
        win._sync_hover_overlays()
        assert win.left_tab_rail.isVisible() is True
        assert len(win.left_tab_rail.tile_ids) == 15
        assert win.left_tab_rail.scroll_area.widget() is not None

        active = service.get_active_tab(work.id)
        assert active is not None
        active_tile = win.left_tab_rail.tile(active.id)
        assert active_tile is not None and active_tile.property("active") is True

        # Left-click switches tab and collapses rail
        target = tabs[0]
        target_tile = win.left_tab_rail.tile(target.id)
        assert target_tile is not None
        release_left = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(10.0, 10.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        target_tile.mouseReleaseEvent(release_left)
        assert service.get_active_tab(work.id).id == target.id
        assert win.left_tab_rail.isVisible() is False

        # Re-open rail, store thumbnail for target, middle-click closes tab & removes thumbnail
        assert win.thumbnail_service.store_thumbnail(target.id, _make_png(640, 360)) is True
        thumb_path = tmp_path / "thumbnails" / f"tab_{target.id}.jpg"
        assert thumb_path.is_file()
        win.left_hover.reset()
        win.left_hover.on_pointer(2.0, 400.0, 1280.0, 800.0, 100.0)
        win.left_hover.tick(350.0)
        win._sync_hover_overlays()

        tile_to_close = win.left_tab_rail.tile(target.id)
        assert tile_to_close is not None
        release_mid = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(10.0, 10.0),
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        tile_to_close.mouseReleaseEvent(release_mid)
        assert service.repo.get_tab(target.id) is None
        assert not thumb_path.exists()

        # New tab button & Overview button
        before_count = len(service.list_tabs(work.id))
        win.left_tab_rail.new_tab_btn.click()
        assert len(service.list_tabs(work.id)) == before_count + 1

        win.left_tab_rail.overview_btn.click()
        assert win.stack.currentIndex() == 1
        assert win.left_tab_rail.isVisible() is False
    finally:
        win.close()
        db.close()


def test_tab_preview_card_actions_clamping_favicon_and_overview_thumb(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        win.resize(900, 600)
        work = win.active_workspace()
        long_url = "https://docs.example.com/very/long/path/with/many/segments/index.html?ref=bowser"
        tab = service.open_tab(work.id, long_url, "Extremely Long Technical Documentation Page Title")
        win._sync_active_workspace_ui(show_toast=False)

        # Open rail
        win.left_hover.on_pointer(2.0, 300.0, 900.0, 600.0, 0.0)
        win.left_hover.tick(250.0)
        win._sync_hover_overlays()

        # Without thumbnail -> placeholder
        win.show_tab_preview(tab.id)
        assert win.tab_preview_card.isVisible() is True
        assert win.tab_preview_card.thumb_label.property("placeholder") is True
        assert "Preview pending" in win.tab_preview_card.thumb_label.text()
        assert win.tab_preview_card.url_label.toolTip() == long_url
        assert win.tab_preview_card.geometry().right() <= win.width()
        assert win.tab_preview_card.geometry().bottom() <= win.height()

        # Store thumbnail + favicon via StubViewport and verify live update
        vp = win._tab_viewports[tab.id]
        assert isinstance(vp, StubViewport)
        vp.set_stub_capture_png_bytes(_make_png(640, 360, (40, 220, 140)))
        win._capture_tab_thumbnail(tab.id)
        assert win.tab_preview_card.thumb_label.property("placeholder") is False
        assert win.tab_preview_card.thumb_label.pixmap() is not None
        assert not win.tab_preview_card.thumb_label.pixmap().isNull()

        vp.trigger_stub_icon(_make_png(32, 32, (255, 80, 40)))
        assert not win.left_tab_rail.tile(tab.id).icon().isNull()

        # Overview TabCard renders cached thumbnail
        win.set_overview_visible(True)
        cards = [c for c in win.overview_page.findChildren(TabCard) if c.tab.id == tab.id]
        assert len(cards) == 1
        assert cards[0].thumb_label is not None
        assert not cards[0].thumb_label.pixmap().isNull()

        # Return to Focus Canvas, copy URL via 📋, close via ×
        win.set_overview_visible(False)
        win.left_hover.on_pointer(2.0, 300.0, 900.0, 600.0, 500.0)
        win.left_hover.tick(750.0)
        win._sync_hover_overlays()
        win.show_tab_preview(tab.id)
        win.tab_preview_card.copy_url_btn.click()
        assert QApplication.clipboard().text() == long_url

        win.tab_preview_card.close_tab_btn.click()
        assert service.repo.get_tab(tab.id) is None
        assert win.tab_preview_card.isVisible() is False
    finally:
        win.close()
        db.close()


def test_frameless_left_band_exempt_keeps_corners_and_outer_rim() -> None:
    rect = QRect(100, 100, 1000, 800)
    exempt = (400, 600)

    # Inside middle-left exempt band -> None so Qt delivers MouseMove to LeftTabRail hotspot
    assert handle_win32_nchittest(rect, 102, 500, left_band_exempt=exempt) is None
    assert handle_win32_nchittest(rect, 100, 400, left_band_exempt=exempt) is None
    assert handle_win32_nchittest(rect, 105, 600, left_band_exempt=exempt) is None

    # Above and below the exempt band -> still HTLEFT
    assert handle_win32_nchittest(rect, 102, 300, left_band_exempt=exempt) == HTLEFT
    assert handle_win32_nchittest(rect, 102, 700, left_band_exempt=exempt) == HTLEFT

    # Corners unaffected
    assert handle_win32_nchittest(rect, 102, 102, left_band_exempt=exempt) == HTTOPLEFT
    assert handle_win32_nchittest(rect, 102, 898, left_band_exempt=exempt) == HTBOTTOMLEFT
