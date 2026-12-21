"""Live entry point for Bowser desktop browser."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

if __package__ in (None, "") and not getattr(sys, "frozen", False):
    _repo_root = str(Path(__file__).resolve().parent.parent)
    if not sys.path or sys.path[0] != _repo_root:
        sys.path.insert(0, _repo_root)

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from src import APP_NAME
from src.core.models import SideAppViewMode
from src.core.shortcuts import ShortcutRegistry
from src.core.uri_router import OpenUrlRequest, parse_bowser_uri, validate_target_url
from src.core.viewport import ViewportFactory, ViewportProtocol
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.paths import db_file_path, profiles_root_path, resolve_data_dir
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.repositories.downloads_repo import DownloadsRepository
from src.repositories.permissions_repo import PermissionsRepository
from src.repositories.settings_repo import SettingsRepository
from src.repositories.shield_repo import ShieldRepository
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.browser_service import BrowserService
from src.services.downloads_service import DownloadsService
from src.services.ipc_bridge import BowserSingleInstance
from src.services.ollama_client import OllamaClient
from src.services.permissions_service import PermissionsService
from src.services.profile_manager import ProfileManager
from src.services.settings_service import (
    PerformanceSettings,
    SettingsService,
    build_chromium_flags,
)
from src.services.shield_service import ShieldService
from src.services.web_memory_service import WebMemoryService
from src.services.windows_integration import is_windows_startup_enabled
from src.ui.main_window import MainWindow
from src.ui.shortcut_filter import GlobalInputFilter
from src.ui.stub_viewport import StubViewport
from src.ui.tray_icon import create_bowser_icon
from src.ui.window_manager import WindowManager


def build_viewport_factory(
    *,
    use_stub: bool,
    profile_manager: ProfileManager | None,
    settings_service: SettingsService | None = None,
) -> ViewportFactory:
    """Create either a StubViewport factory or a live QtWebEngineViewport factory."""
    if use_stub:
        def _stub_factory(profile_key: str, is_ephemeral: bool, view_mode: str) -> ViewportProtocol:
            return StubViewport(profile_key, is_ephemeral=is_ephemeral, view_mode=view_mode)

        return _stub_factory

    assert profile_manager is not None
    from src.ui.web_viewport import QtWebEngineViewport

    def _web_factory(profile_key: str, is_ephemeral: bool, view_mode: str) -> ViewportProtocol:
        if profile_key.startswith("side_app_"):
            mode: SideAppViewMode = "mobile" if view_mode == "mobile" else "desktop"
            profile = profile_manager.get_side_app_profile(mode)
        else:
            profile = profile_manager.get_workspace_profile(profile_key, is_ephemeral=is_ephemeral)
        smooth_scrolling = True
        clipboard_enabled = True
        if settings_service is not None:
            smooth_scrolling = settings_service.get_performance().smooth_scrolling
            clipboard_enabled = settings_service.get_permission_default("clipboard") != "deny"
        vp = QtWebEngineViewport(
            profile,
            profile_key,
            on_dispose=profile_manager.unregister_viewport,
            smooth_scrolling=smooth_scrolling,
            clipboard_enabled=clipboard_enabled,
        )
        profile_manager.register_viewport(vp)
        return vp

    return _web_factory


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bowser desktop browser")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override runtime data directory (defaults to %%APPDATA%%\\Bowser\\)",
    )
    parser.add_argument(
        "--stub",
        action="store_true",
        help="Run with Chromium-free StubViewport instead of QtWebEngine",
    )
    parser.add_argument(
        "--overview",
        action="store_true",
        help="Open directly on the Workspaces & Tabs Overview Page",
    )
    parser.add_argument(
        "--auto-close-ms",
        type=int,
        default=0,
        help="Optional timer in ms to automatically close after startup (smoke runs)",
    )
    parser.add_argument(
        "--open-url",
        type=str,
        default=None,
        help="Open a URL in the running or new Bowser instance",
    )
    parser.add_argument(
        "--workspace",
        type=str,
        default=None,
        help="Target workspace name for --open-url",
    )
    parser.add_argument(
        "--ephemeral",
        action="store_true",
        help="Open --open-url inside a new ephemeral mission workspace",
    )
    parser.add_argument(
        "--open-uri",
        type=str,
        default=None,
        help="Open a bowser://open?... custom protocol URI",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Verify WAL DB, StubViewport MainWindow startup, and exit 0",
    )
    parser.add_argument(
        "--gpu",
        action="store_true",
        help="Force Chromium GPU acceleration on (overrides saved setting)",
    )
    parser.add_argument(
        "--no-gpu",
        action="store_true",
        help="Force Chromium GPU acceleration off (safe fallback for driver issues)",
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start minimized to the system tray (used at Windows startup)",
    )
    return parser.parse_args(argv)


def _configure_qtwebengine_env(
    perf: PerformanceSettings,
    *,
    force_gpu: bool,
    force_no_gpu: bool,
) -> None:
    """Configure QTWEBENGINE_CHROMIUM_FLAGS and optional QQuickWindow GraphicsApi pre-QApplication."""
    flags = build_chromium_flags(
        perf,
        existing_flags=os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""),
        force_gpu=force_gpu,
        force_no_gpu=force_no_gpu,
    )
    if flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = flags

    if perf.graphics_api != "auto" and not force_no_gpu:
        from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

        api_map = {
            "d3d11": QSGRendererInterface.GraphicsApi.Direct3D11,
            "opengl": QSGRendererInterface.GraphicsApi.OpenGL,
            "software": QSGRendererInterface.GraphicsApi.Software,
        }
        chosen = api_map.get(perf.graphics_api)
        if chosen is not None:
            QQuickWindow.setGraphicsApi(chosen)


def _resolve_inbound_request(args: argparse.Namespace) -> OpenUrlRequest | None:
    if args.open_uri:
        return parse_bowser_uri(args.open_uri)
    if args.open_url:
        return OpenUrlRequest(
            url=validate_target_url(args.open_url),
            workspace=args.workspace.strip() if args.workspace else None,
            ephemeral=bool(args.ephemeral),
        )
    return None


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    data_dir = resolve_data_dir(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    db = DatabaseManager(db_file_path(data_dir))
    apply_migrations(db)
    seed_defaults_if_empty(db)

    settings_service = SettingsService(SettingsRepository(db))
    permissions_service = PermissionsService(PermissionsRepository(db), settings_service)
    use_stub = bool(args.stub or args.smoke_test)
    if not use_stub:
        _configure_qtwebengine_env(
            settings_service.get_performance(),
            force_gpu=bool(args.gpu),
            force_no_gpu=bool(args.no_gpu),
        )

    if args.smoke_test:
        journal = str(db.connection.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
        if journal != "wal":
            db.close()
            raise RuntimeError(f"Expected SQLite WAL mode, got {journal!r}")

    inbound_request = _resolve_inbound_request(args)

    repo = BrowserRepository(db)
    service = BrowserService(repo)
    shield_service = ShieldService(ShieldRepository(db), settings_service=settings_service)
    ollama_client = OllamaClient(base_url=settings_service.get_ollama_endpoint())
    web_memory_service = WebMemoryService(
        WebMemoryRepository(db),
        ollama_client=ollama_client,
    )
    registry = ShortcutRegistry()

    app = QApplication.instance() or QApplication(sys.argv)
    if isinstance(app, QApplication):
        app.setApplicationName(APP_NAME)
        app.setWindowIcon(create_bowser_icon(64))

    ipc_server: BowserSingleInstance | None = None
    if not args.smoke_test:
        ipc_server = BowserSingleInstance(data_dir, parent=app)
        if inbound_request is not None and ipc_server.try_forward_to_running(inbound_request):
            db.close()
            return 0
        ipc_server.start_listening()

    interceptor = None
    profile_manager = None
    if not use_stub:
        from src.browser.request_interceptor import BowserUrlRequestInterceptor

        interceptor = BowserUrlRequestInterceptor(shield_service.policy, parent=app)
        profile_manager = ProfileManager(
            profiles_root_path(data_dir),
            url_request_interceptor=interceptor,
        )

    factory = build_viewport_factory(
        use_stub=use_stub,
        profile_manager=profile_manager,
        settings_service=settings_service,
    )
    downloads_service = DownloadsService(
        DownloadsRepository(db),
        settings_service,
        parent=app,
    )

    window_manager = WindowManager(
        service=service,
        shortcut_registry=registry,
        viewport_factory=factory,
        profile_manager=profile_manager,
        shield_service=shield_service,
        web_memory_service=web_memory_service,
        ollama_client=None if args.smoke_test else ollama_client,
        data_dir=data_dir,
        settings_service=settings_service,
        permissions_service=permissions_service,
        downloads_service=downloads_service,
        ipc_server=ipc_server,
        interceptor=interceptor,
        parent=app,
    )

    window = MainWindow(
        service=service,
        shortcut_registry=registry,
        viewport_factory=factory,
        profile_manager=profile_manager,
        shield_service=shield_service,
        web_memory_service=web_memory_service,
        ollama_client=None if args.smoke_test else ollama_client,
        data_dir=data_dir,
        ipc_server=ipc_server,
        settings_service=settings_service,
        permissions_service=permissions_service,
        downloads_service=downloads_service,
        auto_probe_ollama=not args.smoke_test,
        enable_tray_icon=not args.smoke_test,
        enable_global_hotkey=not args.smoke_test,
        startup_enabled=is_windows_startup_enabled(),
        start_in_overview=args.overview,
        window_id="main",
        window_manager=window_manager,
    )
    window_manager.register_window(window, primary=True)
    if isinstance(app, QApplication) and window.tray_icon is not None:
        app.setQuitOnLastWindowClosed(False)
    if interceptor is not None:
        interceptor.request_blocked.connect(
            window.on_shield_request_blocked,
            Qt.ConnectionType.QueuedConnection,
        )
        interceptor.ad_blocked.connect(
            window.on_ad_blocked,
            Qt.ConnectionType.QueuedConnection,
        )

    input_filter = GlobalInputFilter(
        registry=registry,
        main_window=window,
        pointer_callback=window.handle_pointer_sample,
        mouse_press_callback=window.handle_global_mouse_press,
        window_provider=window_manager.windows,
        parent=app,
    )
    input_filter.action_triggered.connect(window.handle_action)
    app.installEventFilter(input_filter)

    if not (args.minimized and window.tray_icon is not None and inbound_request is None):
        window.show()
    if inbound_request is not None and not args.smoke_test:
        QTimer.singleShot(0, lambda req=inbound_request: window.open_external_request(req))

    if args.smoke_test:
        QTimer.singleShot(50, window.quit_application)
    elif args.auto_close_ms > 0:
        QTimer.singleShot(args.auto_close_ms, window.quit_application)

    exit_code = app.exec()
    db.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
