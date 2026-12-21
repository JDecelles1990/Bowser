"""Offscreen tests for SpotlightUrlBar Pinned Favorites Icon Strip and favicon persistence."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QPushButton

from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.paths import favicons_root_path
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_png(width: int = 32, height: int = 32, color: tuple[int, int, int] = (0, 229, 255)) -> bytes:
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


def test_migration_008_favorite_favicons_idempotent(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "mig8.db")
    try:
        applied = apply_migrations(db)
        assert 8 in applied
        assert apply_migrations(db) == []
        seed_defaults_if_empty(db)

        repo = BrowserRepository(db)
        fav = repo.list_favorites(workspace_id=None)[0]
        assert fav.favicon_path == ""

        updated = repo.update_favorite_favicon_path(fav.id, "C:/fake/favorite_1.png")
        assert updated is not None and updated.favicon_path == "C:/fake/favorite_1.png"

        # Simulate pre-existing favicon_path column when Migration 8 re-runs.
        with db.transaction() as tx:
            tx.execute("DELETE FROM schema_migrations WHERE version = 8")
        assert apply_migrations(db) == [8]
    finally:
        db.close()


def test_favorite_favicon_persistence_fallback_overview_and_cleanup(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        ws = win.active_workspace()
        png_bytes = _make_png(48, 48, (168, 85, 247))

        # Pin a favorite WITH favicon bytes
        fav_icon, created = service.pin_favorite(
            workspace_id=ws.id,
            title="Docs",
            url="https://docs.python.org/3/",
            icon_emoji="",
            favicon_bytes=png_bytes,
            data_dir=tmp_path,
        )
        assert created is True
        expected_png = favicons_root_path(tmp_path) / f"favorite_{fav_icon.id}.png"
        assert expected_png.is_file()
        assert Path(fav_icon.favicon_path) == expected_png
        with Image.open(expected_png) as img:
            assert img.size == (32, 32)
            assert img.format == "PNG"

        # Pin a favorite WITHOUT favicon (should fall back to hostname monogram, never 📌)
        fav_mono, created_mono = service.pin_favorite(
            workspace_id=ws.id,
            title="Linear",
            url="https://linear.app/issues",
            icon_emoji="📌",
            data_dir=tmp_path,
        )
        assert created_mono is True

        # Open Spotlight and verify icon rendering
        win.handle_action("focus_url_bar")
        qapp.processEvents()
        icon_tile = win.spotlight.favorite_tile(fav_icon.id)
        mono_tile = win.spotlight.favorite_tile(fav_mono.id)
        assert icon_tile is not None
        assert not icon_tile.icon().isNull()
        assert icon_tile.text() == ""

        assert mono_tile is not None
        assert mono_tile.icon().isNull()
        assert mono_tile.text() != ""
        assert mono_tile.text() != "📌"

        # Verify OverviewPage reuses cached favicon QIcon on favorite chips
        win.set_overview_visible(True)
        qapp.processEvents()
        chips = [
            btn
            for btn in win.overview_page.findChildren(QPushButton)
            if btn.property("class") == "FavoriteChip" and btn.toolTip() == fav_icon.url
        ]
        assert chips, "Expected Overview favorite chip for pinned Docs favorite"
        assert not chips[0].icon().isNull()

        # Verify unpin deletes PNG file from disk
        assert service.remove_favorite(fav_icon.id, data_dir=tmp_path) is True
        assert not expected_png.exists()
    finally:
        win.close()
        db.close()


def test_spotlight_strip_always_visible_focus_and_click_behaviors(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        ws = win.active_workspace()
        ws_favs = service.list_workspace_favorites(ws.id)
        global_favs = service.list_global_favorites()
        assert ws_favs and global_favs
        target_ws_fav = ws_favs[0]
        target_global_fav = global_favs[0]

        # Navigate active tab to a live URL with cached favicon
        active_tab = service.get_active_tab(ws.id)
        assert active_tab is not None
        vp = win.active_viewport()
        assert vp is not None
        vp.load_url("https://example.org/app?tab=1")
        qapp.processEvents()

        # Ctrl+T duplicates active tab & pre-fills URL box; strip MUST stay visible with both scopes
        win.handle_action("new_tab")
        qapp.processEvents()
        assert win.spotlight.isVisible() is True
        assert win.spotlight.input.text() == "https://example.org/app?tab=1"
        assert win.spotlight.input.hasFocus() is True
        tile_ids = win.spotlight.favorite_tile_ids
        assert target_ws_fav.id in tile_ids
        assert target_global_fav.id in tile_ids
        assert tile_ids.index(target_ws_fav.id) < tile_ids.index(target_global_fav.id)

        # All favorite tiles and '+' button must have NoFocus
        for tid in tile_ids:
            tile = win.spotlight.favorite_tile(tid)
            assert tile is not None
            assert tile.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert win.spotlight.pin_fav_btn is not None
        assert win.spotlight.pin_fav_btn.focusPolicy() == Qt.FocusPolicy.NoFocus

        # Click '+' to pin current website without duplicating
        before_count = len(service.list_workspace_favorites(ws.id))
        win.spotlight.pin_fav_btn.click()
        qapp.processEvents()
        after_first = service.list_workspace_favorites(ws.id)
        assert len(after_first) == before_count + 1
        assert win.spotlight.input.hasFocus() is True

        # Clicking '+' again deduplicates cleanly
        assert win.spotlight.pin_fav_btn is not None
        win.spotlight.pin_fav_btn.click()
        qapp.processEvents()
        assert len(service.list_workspace_favorites(ws.id)) == before_count + 1

        # Left-click navigates active tab and closes Spotlight
        tile = win.spotlight.favorite_tile(target_global_fav.id)
        assert tile is not None
        tile.click()
        qapp.processEvents()
        assert win.spotlight.isVisible() is False
        assert win.active_viewport().current_url() == target_global_fav.url

        # Middle-click opens favorite in a new adjacent tab and closes Spotlight
        tabs_before = service.list_tabs(ws.id)
        active_before = service.get_active_tab(ws.id)
        assert active_before is not None
        active_idx_before = next(i for i, t in enumerate(tabs_before) if t.id == active_before.id)

        win.handle_action("focus_url_bar")
        qapp.processEvents()
        mid_tile = win.spotlight.favorite_tile(target_ws_fav.id)
        assert mid_tile is not None
        mid_event = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.MiddleButton,
            Qt.KeyboardModifier.NoModifier,
        )
        mid_tile.mousePressEvent(mid_event)
        qapp.processEvents()
        assert win.spotlight.isVisible() is False

        tabs_after = service.list_tabs(ws.id)
        assert len(tabs_after) == len(tabs_before) + 1
        assert tabs_after[active_idx_before + 1].is_active is True
        assert tabs_after[active_idx_before + 1].url == target_ws_fav.url

        # Ctrl+Click also opens in a new adjacent tab
        win.handle_action("focus_url_bar")
        qapp.processEvents()
        ctrl_tile = win.spotlight.favorite_tile(target_global_fav.id)
        assert ctrl_tile is not None
        ctrl_press = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
        )
        ctrl_release = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
        )
        ctrl_tile.mousePressEvent(ctrl_press)
        ctrl_tile.mouseReleaseEvent(ctrl_release)
        qapp.processEvents()
        assert win.spotlight.isVisible() is False
        assert len(service.list_tabs(ws.id)) == len(tabs_after) + 1
    finally:
        win.close()
        db.close()


def test_scope_toggle_ctrl_d_favicon_and_live_icon_refresh(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        ws = win.active_workspace()
        tab = service.get_active_tab(ws.id)
        vp = win.active_viewport()
        assert tab is not None and vp is not None
        vp.load_url("https://news.ycombinator.com/")
        qapp.processEvents()

        # Simulate tab favicon arriving before Ctrl+D
        png_bytes = _make_png(32, 32, (255, 102, 0))
        win._on_viewport_icon_changed(tab.id, png_bytes)
        qapp.processEvents()

        # Ctrl+D pins current page WITH cached favicon
        win.handle_action("bookmark_current_page")
        qapp.processEvents()
        ws_favs = service.list_workspace_favorites(ws.id)
        hn_fav = next(f for f in ws_favs if "news.ycombinator.com" in f.url)
        assert hn_fav.favicon_path and Path(hn_fav.favicon_path).is_file()

        # Toggle scope workspace -> global -> workspace via Spotlight signal
        win._on_spotlight_favorite_toggle_scope(hn_fav.id)
        reloaded_global = service.get_favorite(hn_fav.id)
        assert reloaded_global is not None and reloaded_global.workspace_id is None

        win._on_spotlight_favorite_toggle_scope(hn_fav.id)
        reloaded_ws = service.get_favorite(hn_fav.id)
        assert reloaded_ws is not None and reloaded_ws.workspace_id == ws.id

        # Add a favorite without a favicon and trigger live on_icon_changed refresh
        bare_fav, _ = service.pin_favorite(
            workspace_id=ws.id,
            title="GitLab",
            url="https://gitlab.com",
            icon_emoji="",
            data_dir=tmp_path,
        )
        assert bare_fav.favicon_path == ""
        vp.load_url("https://gitlab.com/dashboard")
        qapp.processEvents()
        win.handle_action("focus_url_bar")
        qapp.processEvents()
        assert win.spotlight.favorite_tile(bare_fav.id).icon().isNull()

        new_icon = _make_png(32, 32, (252, 109, 38))
        vp.trigger_stub_icon(new_icon)
        qapp.processEvents()
        refreshed = service.get_favorite(bare_fav.id)
        assert refreshed is not None and Path(refreshed.favicon_path).is_file()
        assert not win.spotlight.favorite_tile(bare_fav.id).icon().isNull()
    finally:
        win.close()
        db.close()
