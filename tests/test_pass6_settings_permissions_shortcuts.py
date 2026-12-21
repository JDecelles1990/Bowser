"""Offscreen tests for Pass 6: GPU flags, site permissions, classic shortcuts, and SettingsPage."""

from __future__ import annotations

from pathlib import Path

from src.core.permissions import normalize_origin
from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportProtocol
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.repositories.permissions_repo import PermissionsRepository
from src.repositories.settings_repo import SettingsRepository
from src.services.browser_service import BrowserService
from src.services.permissions_service import PermissionsService
from src.services.settings_service import (
    PerformanceSettings,
    SettingsService,
    build_chromium_flags,
)
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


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


def test_settings_service_and_chromium_flags_builder(tmp_path: Path) -> None:
    db, _service = _make_service_and_db(tmp_path)
    try:
        ss = SettingsService(SettingsRepository(db))
        perf = ss.get_performance()
        assert perf.hardware_acceleration is True
        assert perf.gpu_rasterization is True
        assert perf.smooth_scrolling is True
        assert perf.graphics_api == "auto"

        flags_on = build_chromium_flags(
            perf,
            existing_flags="--custom-flag=1 --disable-gpu",
            platform="win32",
        )
        tokens_on = flags_on.split()
        assert "--custom-flag=1" in tokens_on
        assert "--disable-gpu" not in tokens_on
        assert "--use-angle=gl" in tokens_on
        assert "--disable-gpu-compositing" in tokens_on
        assert "--enable-gpu-rasterization" in tokens_on
        assert "--ignore-gpu-blocklist" in tokens_on
        assert "--enable-zero-copy" not in tokens_on
        assert "--enable-smooth-scrolling" in tokens_on

        # Explicit d3d11 and user-supplied --use-angle are honored
        flags_d3d = build_chromium_flags(
            PerformanceSettings(True, True, True, "d3d11"),
            platform="win32",
        )
        assert "--use-angle=d3d11" in flags_d3d
        assert "--enable-zero-copy" in flags_d3d
        flags_custom_angle = build_chromium_flags(
            perf,
            existing_flags="--use-angle=vulkan",
            platform="win32",
        )
        assert "--use-angle=vulkan" in flags_custom_angle
        assert "--use-angle=gl" not in flags_custom_angle

        # OpenGL forces --use-angle=gl even on non-Windows
        flags_gl = build_chromium_flags(
            PerformanceSettings(True, True, True, "opengl"),
            platform="linux",
        )
        assert "--use-angle=gl" in flags_gl

        flags_no_gpu = build_chromium_flags(
            perf,
            existing_flags="--custom-flag=1",
            force_no_gpu=True,
        )
        assert "--disable-gpu" in flags_no_gpu
        assert "--enable-gpu-rasterization" not in flags_no_gpu
        assert "--custom-flag=1" in flags_no_gpu

        saved = ss.save_performance(
            PerformanceSettings(
                hardware_acceleration=False,
                gpu_rasterization=False,
                smooth_scrolling=True,
                graphics_api="opengl",
            )
        )
        assert saved.graphics_api == "opengl"
        reloaded = ss.get_performance()
        assert reloaded.hardware_acceleration is False
        assert reloaded.gpu_rasterization is False
        assert reloaded.graphics_api == "opengl"
    finally:
        db.close()


def test_permissions_origin_normalization_and_banner_flow(qapp, tmp_path: Path) -> None:  # noqa: ANN001
    assert normalize_origin("https://MicTests.com:443/path?x=1") == "https://mictests.com"
    assert normalize_origin("http://localhost:8080/call") == "http://localhost:8080"
    assert normalize_origin("about:blank") == ""

    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        win._on_spotlight_submitted("https://mictests.com")
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)

        # 1. Default policy is 'ask' -> shows PermissionPromptBanner
        res1 = vp.trigger_stub_permission("https://mictests.com/test", "microphone")
        assert win.permission_banner.isVisible() is True
        assert res1 == []

        # Allow Once -> grants request without persisting to SQLite
        win.permission_banner.allow_once_btn.click()
        assert res1 == [True]
        assert win.permission_banner.isVisible() is False
        assert win.permissions_service.list_rules() == []

        # 2. Allow Always -> grants request AND persists rule; next request auto-grants silently
        res2 = vp.trigger_stub_permission("https://mictests.com/test", "microphone")
        assert win.permission_banner.isVisible() is True
        win.permission_banner.allow_always_btn.click()
        assert res2 == [True]
        rules = win.permissions_service.list_rules()
        assert len(rules) == 1
        assert rules[0].origin == "https://mictests.com"
        assert rules[0].decision == "allow"

        res3 = vp.trigger_stub_permission("https://mictests.com/test", "microphone")
        assert res3 == [True]
        assert win.permission_banner.isVisible() is False

        # 3. Deny Always persists and blocks silently
        res4 = vp.trigger_stub_permission("https://noisy.example.com", "notifications")
        assert win.permission_banner.isVisible() is True
        win.permission_banner.deny_always_btn.click()
        assert res4 == [False]
        res5 = vp.trigger_stub_permission("https://noisy.example.com", "notifications")
        assert res5 == [False]
        assert win.permission_banner.isVisible() is False

        # 4. Esc dismisses banner as Deny Once
        res6 = vp.trigger_stub_permission("https://cam.example.com", "camera")
        assert win.permission_banner.isVisible() is True
        win.handle_action("dismiss_overlay")
        assert res6 == [False]
        assert win.permission_banner.isVisible() is False

        # 5. Ephemeral workspace NEVER persists permanent 'allow' to site_permissions
        win.handle_action("new_ephemeral_workspace")
        ephem_vp = win.active_viewport()
        assert isinstance(ephem_vp, StubViewport)
        res_ephem = ephem_vp.trigger_stub_permission("https://meet.ephem.example", "microphone")
        assert win.permission_banner.isVisible() is True
        assert "Session" in win.permission_banner.allow_always_btn.text()
        win.permission_banner.allow_always_btn.click()
        assert res_ephem == [True]
        assert all(
            r.origin != "https://meet.ephem.example"
            for r in win.permissions_service.list_rules()
        )
    finally:
        win.close()
        db.close()


def test_classic_browser_shortcuts_end_to_end(qapp, tmp_path: Path) -> None:  # noqa: ANN001
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        work = win.active_workspace()
        for i in range(9):
            service.open_tab(work.id, f"https://tab{i + 1}.example.com", f"Tab {i + 1}")
        tabs = service.list_tabs(work.id)
        assert len(tabs) == 10

        # Ctrl+9 always jumps to LAST tab even with 10 tabs
        service.activate_tab(work.id, tabs[0].id)
        win.handle_action("jump_tab_9")
        assert service.get_active_tab(work.id).id == tabs[-1].id

        # Ctrl+PageDown wraps to first tab; Ctrl+PageUp wraps back to last tab
        win.handle_action("next_tab")
        assert service.get_active_tab(work.id).id == tabs[0].id
        win.handle_action("prev_tab")
        assert service.get_active_tab(work.id).id == tabs[-1].id

        # Alt+D / F6 opens Spotlight URL bar (select-all)
        win._sync_active_workspace_ui(show_toast=False)
        win.handle_action("focus_url_bar")
        assert win.spotlight.isVisible() is True
        assert win.spotlight.input.selectedText() == tabs[-1].url
        win.handle_action("dismiss_overlay")
        assert win.spotlight.isVisible() is False

        # Reload & Hard Reload
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)
        win.handle_action("reload_active_tab")
        win.handle_action("hard_reload_active_tab")
        assert vp.reload_count == 1
        assert vp.hard_reload_count == 1

        # Find in page: Ctrl+F -> F3 -> Shift+F3 -> Esc clears
        win.handle_action("open_find_bar")
        assert win.find_bar.isVisible() is True
        win.find_bar.input.setText("bowser")
        win.handle_action("find_next")
        win.handle_action("find_prev")
        assert ("bowser", False) in vp.find_queries
        assert ("bowser", True) in vp.find_queries
        win.handle_action("dismiss_overlay")
        assert win.find_bar.isVisible() is False
        assert vp.find_cleared_count >= 1

        # Zoom in / out / reset
        win.handle_action("zoom_in")
        assert vp.zoom_factor == 1.1
        win.handle_action("zoom_out")
        assert vp.zoom_factor == 1.0
        win.handle_action("zoom_in")
        win.handle_action("reset_zoom")
        assert vp.zoom_factor == 1.0

        # Ctrl+D bookmarks active page to workspace favorites
        before_favs = len(service.list_workspace_favorites(work.id))
        win.handle_action("bookmark_current_page")
        assert len(service.list_workspace_favorites(work.id)) == before_favs + 1

        # Ctrl+H toggles Web Memory drawer
        win.handle_action("toggle_web_memory")
        assert win.web_memory_drawer.isVisible() is True
        win.handle_action("dismiss_overlay")
        assert win.web_memory_drawer.isVisible() is False

        # F11 toggles fullscreen cleanly
        win.handle_action("toggle_fullscreen")
        win.handle_action("toggle_fullscreen")
    finally:
        win.close()
        db.close()


def test_settings_page_ui_persistence_and_chrome_gpu_button(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db, service = _make_service_and_db(tmp_path)
    win = _make_window(service, tmp_path)
    try:
        # Open via TopGlassPill ⚙️ button
        win.top_pill.settings_btn.click()
        assert win.stack.currentIndex() == 2

        sp = win.settings_page
        # Toggle Performance & GPU options and verify persistence
        sp.hw_accel_cb.setChecked(False)
        sp.graphics_api_combo.setCurrentIndex(sp.graphics_api_combo.findData("d3d11"))
        perf = win.settings_service.get_performance()
        assert perf.hardware_acceleration is False
        assert perf.graphics_api == "d3d11"

        # Permission defaults persist
        mic_combo = sp.perm_default_combos["microphone"]
        mic_combo.setCurrentIndex(mic_combo.findData("allow"))
        assert win.settings_service.get_permission_default("microphone") == "allow"

        # Per-origin rule appears in table and can be removed
        rule = win.permissions_service.set_rule("https://voice.example.com", "microphone", "allow")
        sp.refresh_permissions_table()
        assert sp.perm_table.rowCount() == 1
        win.permissions_service.remove_rule(rule.id)
        sp.refresh_permissions_table()
        assert sp.perm_table.rowCount() == 0

        # Shield / Exclusion / Redaction management
        sp.shield_input.setText("prod.example.com")
        sp._on_add_shield_domain()
        assert win.shield_service.is_shielded("prod.example.com") is True

        sp.exclusion_input.setText("*.secret.local")
        sp._on_add_exclusion()
        assert any(
            e.domain_pattern == "*.secret.local"
            for e in win.web_memory_service.repo.list_exclusions()
        )

        sp.redaction_input.setText("TOP-SECRET-TOKEN")
        sp._on_add_redaction_keyword()
        assert any(
            r.pattern == "TOP-SECRET-TOKEN"
            for r in win.capture_service.redaction_repo.list_rules(enabled_only=False)
        )

        # Shortcuts table populated dynamically from ShortcutRegistry
        assert sp.shortcuts_table.rowCount() == len(win.shortcut_registry.list_bindings())

        # Open chrome://gpu button opens tab & returns to Focus Canvas
        sp.open_gpu_btn.click()
        assert win.stack.currentIndex() == 0
        assert win.active_viewport().current_url() == "chrome://gpu"

        # Ctrl+, opens Settings and Esc returns to Focus Canvas
        win.handle_action("open_settings")
        assert win.stack.currentIndex() == 2
        win.handle_action("dismiss_overlay")
        assert win.stack.currentIndex() == 0
    finally:
        win.close()
        db.close()
