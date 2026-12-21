"""Offscreen tests for Right Sidebar / Favorite right-click delete and Websites Export."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog

from src.core.hover import HoverState
from src.core.links_export import (
    serialize_all_links_json,
    serialize_favorites_html,
    serialize_favorites_json,
    serialize_side_apps_json,
)
from src.core.models import Favorite, SideApp
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.paths import favicons_root_path
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_png(color: tuple[int, int, int] = (0, 229, 255)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_env(tmp_path: Path) -> tuple[DatabaseManager, BrowserService, MainWindow]:
    db = DatabaseManager(tmp_path / "bowser.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    service = BrowserService(BrowserRepository(db))
    clock = [0.0]
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        clock_ms=lambda: clock[0],
        capture_debounce_ms=60_000,
    )
    win.resize(1280, 800)
    win.show()
    return db, service, win


def test_links_export_serializers_json_html_escaping_and_empty() -> None:
    fixed_ts = "2026-12-20T15:00:00+00:00"
    apps = [
        SideApp(
            id=1,
            title='Notes & "Docs"',
            url="https://notes.example.com/?a=1&b=2",
            icon_emoji="📝",
            view_mode="mobile",
            sort_order=0,
            favicon_path="C:/Users/secret/AppData/favicons/side_app_1.png",
        )
    ]
    favs = [
        Favorite(
            id=10,
            workspace_id=None,
            title='Global <News> & "Tech"',
            url="https://news.example.com/?q=a&b=<x>",
            icon_emoji="🌐",
            sort_order=0,
            favicon_path="C:/Users/secret/AppData/favicons/favorite_10.png",
        ),
        Favorite(
            id=11,
            workspace_id=7,
            title="Work Portal",
            url="https://portal.example.com/",
            icon_emoji="",
            sort_order=0,
            favicon_path="C:/Users/secret/AppData/favicons/favorite_11.png",
        ),
    ]
    ws_names = {7: "Dev & <Ops>"}

    # Side-Apps JSON omits local favicon_path
    side_raw = serialize_side_apps_json(apps, exported_at_utc=fixed_ts)
    assert "favicon_path" not in side_raw
    side_data = json.loads(side_raw)
    assert side_data["schema_version"] == 1
    assert side_data["app"] == "Bowser"
    assert side_data["exported_at_utc"] == fixed_ts
    assert side_data["side_apps"] == [
        {
            "title": 'Notes & "Docs"',
            "url": "https://notes.example.com/?a=1&b=2",
            "view_mode": "mobile",
            "icon_emoji": "📝",
            "sort_order": 0,
        }
    ]

    # Favorites JSON omits local favicon_path and preserves scope/workspace_name
    fav_raw = serialize_favorites_json(favs, ws_names, exported_at_utc=fixed_ts)
    assert "favicon_path" not in fav_raw
    fav_data = json.loads(fav_raw)
    assert fav_data["schema_version"] == 1
    assert fav_data["favorites"][0]["scope"] == "global"
    assert fav_data["favorites"][0]["workspace_name"] is None
    assert fav_data["favorites"][1]["scope"] == "workspace"
    assert fav_data["favorites"][1]["workspace_name"] == "Dev & <Ops>"

    # Combined backup JSON
    all_raw = serialize_all_links_json(apps, favs, ws_names, exported_at_utc=fixed_ts)
    assert "favicon_path" not in all_raw
    all_data = json.loads(all_raw)
    assert len(all_data["side_apps"]) == 1
    assert len(all_data["favorites"]) == 2

    # Netscape HTML groups Global Favorites + Workspace folder and escapes HTML entities
    html_out = serialize_favorites_html(favs, ws_names, exported_at_utc=fixed_ts)
    assert html_out.startswith("<!DOCTYPE NETSCAPE-Bookmark-file-1>")
    assert "<DT><H3>Global Favorites</H3>" in html_out
    assert "<DT><H3>Dev &amp; &lt;Ops&gt;</H3>" in html_out
    assert "Global &lt;News&gt; &amp; &quot;Tech&quot;" in html_out
    assert 'HREF="https://news.example.com/?q=a&amp;b=&lt;x&gt;"' in html_out
    assert "favicon_path" not in html_out

    # Empty lists serialize cleanly
    empty_side = json.loads(serialize_side_apps_json([], exported_at_utc=fixed_ts))
    empty_fav = json.loads(serialize_favorites_json([], {}, exported_at_utc=fixed_ts))
    empty_all = json.loads(serialize_all_links_json([], [], {}, exported_at_utc=fixed_ts))
    empty_html = serialize_favorites_html([], {}, exported_at_utc=fixed_ts)
    assert empty_side["side_apps"] == []
    assert empty_fav["favorites"] == []
    assert empty_all["side_apps"] == [] and empty_all["favorites"] == []
    assert "<!DOCTYPE NETSCAPE-Bookmark-file-1>" in empty_html


def test_delete_side_app_and_context_menu_hover_lock_on_main_window(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service, win = _make_env(tmp_path)
    try:
        pinned = service.pin_side_app(
            title="Docs App",
            url="https://docs.example.com",
            favicon_bytes=_make_png(),
            data_dir=tmp_path,
        )
        png_path = favicons_root_path(tmp_path) / f"side_app_{pinned.id}.png"
        assert png_path.is_file()

        # Context menu exists on saved Side-App buttons, never on '+' pin button
        win._refresh_side_apps_popover()
        btn = win.right_popover.button_for(pinned.id)
        assert btn is not None
        assert btn.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
        assert win.right_popover.pin_btn is not None
        assert win.right_popover.pin_btn.contextMenuPolicy() != Qt.ContextMenuPolicy.CustomContextMenu

        menu = win.right_popover.build_item_context_menu(pinned, btn)
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert labels == [
            "↗ Open in Side Panel",
            "📋 Copy URL",
            "🗑️ Delete Saved Website",
        ]
        menu.deleteLater()

        # Hover-lock guard keeps hover-revealed rail open while menu is open
        win.right_hover.on_pointer(win.width() - 2.0, win.height() / 2.0, float(win.width()), float(win.height()), 0.0)
        win.right_hover.tick(250.0)
        assert win.right_hover.state == HoverState.VISIBLE
        win.right_popover.context_menu_opened.emit()
        assert win.right_hover.state == HoverState.FOCUS_LOCKED
        win.right_hover.tick(5000.0)
        assert win.right_hover.state == HoverState.FOCUS_LOCKED
        win.right_popover.context_menu_closed.emit()
        assert win.right_hover.state == HoverState.VISIBLE

        # Open pinned Side-App and trigger Delete -> deletes row + PNG + collapses SidePane
        win.open_side_app(pinned.id)
        qapp.processEvents()
        assert win.side_pane.isVisible() is True
        win.right_popover.unpin_side_app_requested.emit(pinned.id)
        qapp.processEvents()
        assert service.get_side_app(pinned.id) is None
        assert not png_path.exists()
        assert win.right_popover.button_for(pinned.id) is None
        assert win.side_pane.isVisible() is False

        # Deleting a non-existent or missing-PNG Side-App tolerates missing PNG cleanly
        no_png = service.pin_side_app(title="No PNG", url="https://nopng.example.com", data_dir=tmp_path)
        deleted = service.delete_side_app(no_png.id, data_dir=tmp_path)
        assert deleted is not None and deleted.id == no_png.id
        assert service.delete_side_app(no_png.id, data_dir=tmp_path) is None

        # Favorite tile context menu exposes Delete Saved Website and deletes cleanly
        ws = win.active_workspace()
        fav, _ = service.pin_favorite(
            workspace_id=ws.id,
            title="Keep",
            url="https://keep.example.com",
            favicon_bytes=_make_png((255, 80, 0)),
            data_dir=tmp_path,
        )
        fav_png = favicons_root_path(tmp_path) / f"favorite_{fav.id}.png"
        assert fav_png.is_file()
        win.handle_action("focus_url_bar")
        qapp.processEvents()
        fav_tile = win.spotlight.favorite_tile(fav.id)
        assert fav_tile is not None
        fmenu = fav_tile.build_context_menu()
        flabels = [a.text() for a in fmenu.actions() if not a.isSeparator()]
        assert "🗑️ Delete Saved Website" in flabels
        fmenu.deleteLater()
        win.spotlight.favorite_unpin_requested.emit(fav.id)
        qapp.processEvents()
        assert service.get_favorite(fav.id) is None
        assert not fav_png.exists()
    finally:
        win.close()
        db.close()


def test_settings_page_website_exports_cancel_and_error_handling(
    qapp, tmp_path: Path, monkeypatch  # noqa: ANN001
) -> None:
    db, service, win = _make_env(tmp_path)
    try:
        win.set_settings_visible(True)
        qapp.processEvents()
        sp = win.settings_page
        side_cnt = len(service.list_side_apps())
        fav_cnt = len(service.list_all_favorites())
        assert sp.export_sidebar_count_lbl.text() == f"Right Sidebar Websites ({side_cnt})"
        assert sp.export_favorites_count_lbl.text() == f"Favorite Websites ({fav_cnt})"

        # Cancel is a silent no-op
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: ("", ""))
        sp.export_sidebar_json_btn.click()
        assert "portable" in sp.export_status_label.text().lower()

        # Export all 4 formats atomically without BOM
        side_path = tmp_path / "out_side.json"
        fav_json_path = tmp_path / "out_fav.json"
        fav_html_path = tmp_path / "out_fav.html"
        all_path = tmp_path / "out_all.json"

        for btn, dest in (
            (sp.export_sidebar_json_btn, side_path),
            (sp.export_favorites_json_btn, fav_json_path),
            (sp.export_favorites_html_btn, fav_html_path),
            (sp.export_all_links_json_btn, all_path),
        ):
            monkeypatch.setattr(
                QFileDialog,
                "getSaveFileName",
                lambda *_a, p=str(dest), **_k: (p, ""),
            )
            btn.click()
            qapp.processEvents()
            assert dest.is_file()
            assert not dest.read_bytes().startswith(b"\xef\xbb\xbf")

        assert len(json.loads(side_path.read_text(encoding="utf-8"))["side_apps"]) == side_cnt
        assert len(json.loads(fav_json_path.read_text(encoding="utf-8"))["favorites"]) == fav_cnt
        all_parsed = json.loads(all_path.read_text(encoding="utf-8"))
        assert len(all_parsed["side_apps"]) == side_cnt
        assert len(all_parsed["favorites"]) == fav_cnt
        assert fav_html_path.read_text(encoding="utf-8").startswith(
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>"
        )

        # Write error surfaces calm inline message without crashing
        def _boom(*_a, **_k):  # noqa: ANN002, ANN003
            raise OSError("disk full")

        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *_a, **_k: (str(tmp_path / "fail.json"), ""),
        )
        monkeypatch.setattr(service, "export_side_apps_json", _boom)
        sp.export_sidebar_json_btn.click()
        assert "failed" in sp.export_status_label.text().lower()
    finally:
        win.close()
        db.close()
