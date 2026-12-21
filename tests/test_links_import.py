"""Offscreen tests for portable website & bookmark import parsers, service, and Settings UI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core.links_import import (
    canonicalize_import_url,
    parse_bowser_json,
    parse_chromium_bookmarks_json,
    parse_links_file,
    parse_netscape_bookmarks_html,
)
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_service(db_path: Path, *, seed: bool = True) -> tuple[DatabaseManager, BrowserService]:
    db = DatabaseManager(db_path)
    apply_migrations(db)
    if seed:
        seed_defaults_if_empty(db)
    return db, BrowserService(BrowserRepository(db))


def test_round_trip_bowser_json_and_netscape_html(tmp_path: Path) -> None:
    src_db, src_svc = _make_service(tmp_path / "src.db", seed=False)
    dst_db, dst_svc = _make_service(tmp_path / "dst.db", seed=False)
    try:
        src_work = src_svc.create_persistent_workspace("Work", "#00E5FF")
        src_ops = src_svc.create_persistent_workspace("Ops", "#22C55E")
        dst_work = dst_svc.create_persistent_workspace("Work", "#00E5FF")

        src_svc.add_side_app(
            title="Chat",
            url="https://chat.example.com/",
            icon_emoji="💬",
            view_mode="mobile",
        )
        src_svc.add_side_app(
            title="Admin",
            url="https://admin.example.com/app",
            icon_emoji="📌",
            view_mode="desktop",
        )
        src_svc.add_favorite(
            workspace_id=None,
            title="Global Docs",
            url="https://docs.example.com/",
            icon_emoji="📌",
        )
        src_svc.add_favorite(
            workspace_id=src_work.id,
            title='Work & "Portal"',
            url="https://work.example.com/?a=1&b=2",
            icon_emoji="",
        )
        src_svc.add_favorite(
            workspace_id=src_ops.id,
            title="Unmatched Ops",
            url="https://ops.example.com/",
            icon_emoji="🛠️",
        )

        side_json = tmp_path / "side.json"
        fav_json = tmp_path / "fav.json"
        all_json = tmp_path / "all.json"
        fav_html = tmp_path / "fav.html"

        src_svc.export_side_apps_json(side_json)
        src_svc.export_favorites_json(fav_json)
        src_svc.export_all_links_json(all_json)
        src_svc.export_favorites_html(fav_html)

        # 1) Combined JSON round-trip with auto workspace matching
        summary = dst_svc.import_links_from_file(all_json, favorite_target="auto")
        assert summary.detected_format == "bowser_all_links_json"
        assert summary.imported_side_apps == 2
        assert summary.skipped_side_apps == 0
        assert summary.imported_favorites == 3
        assert summary.skipped_favorites == 0
        assert summary.skipped_invalid == 0

        apps = dst_svc.list_side_apps()
        assert [(a.title, a.view_mode, a.icon_emoji, a.favicon_path) for a in apps] == [
            ("Chat", "mobile", "💬", ""),
            ("Admin", "desktop", "", ""),
        ]

        global_favs = dst_svc.list_global_favorites()
        work_favs = dst_svc.list_workspace_favorites(dst_work.id)
        assert {f.title for f in global_favs} == {"Global Docs", "Unmatched Ops"}
        assert all(f.icon_emoji != "📌" and f.favicon_path == "" for f in global_favs)
        assert [f.title for f in work_favs] == ['Work & "Portal"']

        # 2) Separate Side-Apps JSON & Favorites JSON into fresh DBs
        s2_db, s2_svc = _make_service(tmp_path / "dst2.db", seed=False)
        try:
            s2_work = s2_svc.create_persistent_workspace("Work", "#00E5FF")
            res_side = s2_svc.import_links_from_file(side_json)
            assert res_side.detected_format == "bowser_side_apps_json"
            assert res_side.imported_side_apps == 2
            assert res_side.imported_favorites == 0

            res_fav = s2_svc.import_links_from_file(fav_json)
            assert res_fav.detected_format == "bowser_favorites_json"
            assert res_fav.imported_side_apps == 0
            assert res_fav.imported_favorites == 3
            assert len(s2_svc.list_workspace_favorites(s2_work.id)) == 1
        finally:
            s2_db.close()

        # 3) Netscape HTML round-trip into fresh DB (decodes HTML entities & matches folder)
        s3_db, s3_svc = _make_service(tmp_path / "dst3.db", seed=False)
        try:
            s3_work = s3_svc.create_persistent_workspace("Work", "#00E5FF")
            res_html = s3_svc.import_links_from_file(fav_html, favorite_target="auto")
            assert res_html.detected_format == "netscape_bookmarks_html"
            assert res_html.imported_favorites == 3
            assert {f.title for f in s3_svc.list_global_favorites()} == {
                "Global Docs",
                "Unmatched Ops",
            }
            w3_favs = s3_svc.list_workspace_favorites(s3_work.id)
            assert len(w3_favs) == 1
            assert w3_favs[0].title == 'Work & "Portal"'
            assert w3_favs[0].url == "https://work.example.com/?a=1&b=2"
        finally:
            s3_db.close()
    finally:
        src_db.close()
        dst_db.close()


def test_chromium_bookmarks_json_nested_folders_and_scheme_safety(tmp_path: Path) -> None:
    payload = {
        "checksum": "abc",
        "version": 1,
        "roots": {
            "bookmark_bar": {
                "type": "folder",
                "name": "Bookmarks bar",
                "children": [
                    {
                        "type": "url",
                        "name": "Root Link",
                        "url": "https://root.example.com/",
                    },
                    {
                        "type": "url",
                        "name": "Bad JS",
                        "url": "javascript:alert(1)",
                    },
                    {
                        "type": "folder",
                        "name": "Work",
                        "children": [
                            {
                                "type": "url",
                                "name": "Portal",
                                "url": "https://portal.example.com",
                            },
                            {
                                "type": "folder",
                                "name": "Deep Subfolder",
                                "children": [
                                    {
                                        "type": "url",
                                        "name": "Nested Tool",
                                        "url": "https://tool.example.com/v1",
                                    },
                                    {
                                        "type": "url",
                                        "name": "Bad Edge",
                                        "url": "edge://settings",
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
            "other": {
                "type": "folder",
                "name": "Other favorites",
                "children": [
                    {
                        "type": "url",
                        "name": "Bad File",
                        "url": "file:///C:/secret.txt",
                    },
                    {
                        "type": "url",
                        "name": "Bad Chrome",
                        "url": "chrome://flags",
                    },
                    {
                        "type": "url",
                        "name": "Docs",
                        "url": "http://intranet.example.local/docs",
                    },
                ],
            },
            "synced": {
                "type": "folder",
                "name": "Mobile favorites",
                "children": [
                    {
                        "type": "url",
                        "name": "Synced Page",
                        "url": "https://synced.example.com/",
                    }
                ],
            },
        },
    }
    bm_path = tmp_path / "Bookmarks"
    bm_path.write_text(json.dumps(payload), encoding="utf-8")

    parsed = parse_chromium_bookmarks_json(bm_path.read_text(encoding="utf-8"))
    assert parsed.detected_format == "chromium_bookmarks_json"
    assert parsed.skipped_invalid == 4
    assert [(f.title, f.scope, f.workspace_name) for f in parsed.favorites] == [
        ("Root Link", "global", None),
        ("Portal", "workspace", "Work"),
        ("Nested Tool", "workspace", "Work"),
        ("Docs", "global", None),
        ("Synced Page", "global", None),
    ]

    db, svc = _make_service(tmp_path / "bm.db", seed=False)
    try:
        ws = svc.create_persistent_workspace("Work", "#00E5FF")
        summary = svc.import_links_from_file(bm_path, favorite_target="auto")
        assert summary.imported_favorites == 5
        assert summary.skipped_invalid == 4
        assert {f.title for f in svc.list_workspace_favorites(ws.id)} == {
            "Portal",
            "Nested Tool",
        }
        assert {f.title for f in svc.list_global_favorites()} == {
            "Root Link",
            "Docs",
            "Synced Page",
        }
    finally:
        db.close()


def test_deduplication_and_invalid_schemes_across_formats(tmp_path: Path) -> None:
    assert canonicalize_import_url("HTTPS://Example.COM/foo/") == "https://example.com/foo"
    for bad in (
        "",
        "javascript:void(0)",
        "file:///etc/passwd",
        "edge://extensions",
        "chrome://gpu",
        "data:text/html,hi",
        "about:blank",
        "https://",
    ):
        assert canonicalize_import_url(bad) == ""

    backup = {
        "schema_version": 1,
        "app": "Bowser",
        "side_apps": [
            {"title": "A", "url": "https://Alpha.Example.com/", "view_mode": "desktop"},
            {"title": "A dup", "url": "https://alpha.example.com", "view_mode": "mobile"},
            {"title": "Bad", "url": "javascript:alert(1)"},
            {"title": "Weird Mode", "url": "https://beta.example.com", "view_mode": "tablet"},
        ],
        "favorites": [
            {"title": "F1", "url": "https://One.Example.com/", "scope": "global"},
            {"title": "F1 dup", "url": "https://one.example.com", "scope": "global"},
            {"title": "Bad file", "url": "file:///C:/a.txt", "scope": "global"},
            {"title": "Bad edge", "url": "edge://newtab", "scope": "global"},
            {"title": "Bad chrome", "url": "chrome://history", "scope": "global"},
        ],
    }
    path = tmp_path / "dedupe.json"
    path.write_text(json.dumps(backup), encoding="utf-8")

    db, svc = _make_service(tmp_path / "dedupe.db", seed=False)
    try:
        first = svc.import_links_from_file(path)
        assert first.imported_side_apps == 2
        assert first.skipped_side_apps == 1
        assert first.imported_favorites == 1
        assert first.skipped_favorites == 1
        assert first.skipped_invalid == 4

        apps = svc.list_side_apps()
        assert apps[1].view_mode == "mobile"

        second = svc.import_links_from_file(path)
        assert second.imported_side_apps == 0
        assert second.skipped_side_apps == 3
        assert second.imported_favorites == 0
        assert second.skipped_favorites == 2
        assert second.skipped_invalid == 4
    finally:
        db.close()


def test_scope_modes_and_ephemeral_fallback(tmp_path: Path) -> None:
    html_file = tmp_path / "marks.html"
    html_file.write_text(
        "\n".join(
            [
                "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
                "<DL><p>",
                "  <DT><H3>Global Favorites</H3>",
                "  <DL><p>",
                '    <DT><A HREF="https://g.example.com">G</A>',
                "  </DL><p>",
                "  <DT><H3>Research</H3>",
                "  <DL><p>",
                '    <DT><A HREF="https://r.example.com">R</A>',
                "  </DL><p>",
                "</DL><p>",
            ]
        ),
        encoding="utf-8",
    )

    db, svc = _make_service(tmp_path / "scopes.db", seed=False)
    try:
        work = svc.create_persistent_workspace("Work", "#00E5FF")
        research = svc.create_persistent_workspace("Research", "#A855F7")
        ephemeral = svc.create_ephemeral_workspace("Temp Mission")

        # 1) "global" forces everything into Global
        r_glob = svc.import_links_from_file(html_file, favorite_target="global")
        assert r_glob.imported_favorites == 2
        assert {f.title for f in svc.list_global_favorites()} == {"G", "R"}
        assert svc.list_workspace_favorites(research.id) == []

        # 2) "active_workspace" routes persistent workspace accurately
        r_ws = svc.import_links_from_file(
            html_file,
            favorite_target="active_workspace",
            active_workspace_id=work.id,
        )
        assert r_ws.imported_favorites == 2
        assert {f.title for f in svc.list_workspace_favorites(work.id)} == {"G", "R"}

        # 3) "active_workspace" with ephemeral workspace falls back cleanly to Global (already present -> skipped)
        r_eph = svc.import_links_from_file(
            html_file,
            favorite_target="active_workspace",
            active_workspace_id=ephemeral.id,
        )
        assert r_eph.imported_favorites == 0
        assert r_eph.skipped_favorites == 2
        assert svc.list_workspace_favorites(ephemeral.id) == []

        # 4) "auto" matches Research case-insensitively
        r_auto = svc.import_links_from_file(html_file, favorite_target="auto")
        assert r_auto.imported_favorites == 1
        assert [f.title for f in svc.list_workspace_favorites(research.id)] == ["R"]

        with pytest.raises(ValueError):
            svc.import_links_from_file(html_file, favorite_target="invalid_mode")
    finally:
        db.close()


def test_malformed_inputs_raise_and_leave_db_untouched(tmp_path: Path) -> None:
    for bad_fn, bad_text in (
        (parse_bowser_json, "{not json"),
        (parse_bowser_json, '{"foo": []}'),
        (parse_chromium_bookmarks_json, '{"version": 1}'),
        (parse_netscape_bookmarks_html, "<html><body>nothing here</body></html>"),
        (parse_links_file, "   "),
        (parse_links_file, "plain random text"),
    ):
        with pytest.raises(ValueError):
            bad_fn(bad_text)

    bad_path = tmp_path / "corrupt.json"
    bad_path.write_text("{broken json", encoding="utf-8")
    db, svc = _make_service(tmp_path / "safe.db", seed=True)
    try:
        before_side = len(svc.list_side_apps())
        before_fav = len(svc.list_all_favorites())
        with pytest.raises(ValueError):
            svc.import_links_from_file(bad_path)
        assert len(svc.list_side_apps()) == before_side
        assert len(svc.list_all_favorites()) == before_fav
    finally:
        db.close()


def test_settings_page_import_buttons_cancel_error_and_ui_refresh(
    qapp, tmp_path: Path, monkeypatch  # noqa: ANN001
) -> None:
    db, service = _make_service(tmp_path / "ui.db", seed=True)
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
    try:
        win.set_settings_visible(True)
        qapp.processEvents()
        sp = win.settings_page
        initial_side = len(service.list_side_apps())
        initial_fav = len(service.list_all_favorites())
        assert sp.export_sidebar_count_lbl.text() == f"Right Sidebar Websites ({initial_side})"
        assert sp.export_favorites_count_lbl.text() == f"Favorite Websites ({initial_fav})"

        # Cancel is a silent no-op
        monkeypatch.setattr(sp, "_choose_open_path", lambda *_a, **_k: "")
        sp.import_bowser_json_btn.click()
        assert len(service.list_side_apps()) == initial_side
        assert len(service.list_all_favorites()) == initial_fav

        # Invalid file shows calm inline error without modifying DB
        bad_file = tmp_path / "bad.html"
        bad_file.write_text("<html>not bookmarks</html>", encoding="utf-8")
        monkeypatch.setattr(sp, "_choose_open_path", lambda *_a, **_k: str(bad_file))
        sp.import_bookmarks_btn.click()
        assert "import failed" in sp.export_status_label.text().lower()
        assert len(service.list_side_apps()) == initial_side
        assert len(service.list_all_favorites()) == initial_fav

        # Valid Bowser backup JSON imports and refreshes RightSideAppPopover, Spotlight, Overview
        active_ws = win.active_workspace()
        backup_path = tmp_path / "backup.json"
        backup_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "app": "Bowser",
                    "side_apps": [
                        {
                            "title": "Imported Panel",
                            "url": "https://panel.imported.example.com",
                            "view_mode": "mobile",
                        }
                    ],
                    "favorites": [
                        {
                            "title": "Imported Fav",
                            "url": "https://fav.imported.example.com",
                            "scope": "workspace",
                            "workspace_name": active_ws.name,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        overview_refreshes = [0]
        orig_overview_refresh = win.overview_page.refresh

        def _counting_refresh() -> None:
            overview_refreshes[0] += 1
            orig_overview_refresh()

        monkeypatch.setattr(win.overview_page, "refresh", _counting_refresh)
        monkeypatch.setattr(sp, "_choose_open_path", lambda *_a, **_k: str(backup_path))

        sp.import_bowser_json_btn.click()
        qapp.processEvents()

        assert "imported 1 sidebar site, 1 favorite" in sp.export_status_label.text().lower()
        assert sp.export_sidebar_count_lbl.text() == f"Right Sidebar Websites ({initial_side + 1})"
        assert sp.export_favorites_count_lbl.text() == f"Favorite Websites ({initial_fav + 1})"
        assert overview_refreshes[0] >= 1

        # RightSideAppPopover updated immediately
        new_app = next(a for a in service.list_side_apps() if a.title == "Imported Panel")
        assert win.right_popover.button_for(new_app.id) is not None

        # SpotlightUrlBar updated immediately
        new_fav = next(f for f in service.list_all_favorites() if f.title == "Imported Fav")
        assert win.spotlight.favorite_tile(new_fav.id) is not None

        # Re-importing same file reports duplicates skipped
        sp.import_bowser_json_btn.click()
        qapp.processEvents()
        assert "imported 0 sidebar sites, 0 favorites" in sp.export_status_label.text().lower()
        assert "2 duplicates skipped" in sp.export_status_label.text().lower()
    finally:
        win.close()
        db.close()
