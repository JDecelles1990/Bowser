"""Tests for Alt+F8 visibility toggle, Bowser 🔥 icon, and Windows Startup helper."""

from __future__ import annotations

from pathlib import Path

from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.services.windows_integration import (
    STARTUP_REG_PATH,
    STARTUP_VALUE_NAME,
    build_startup_command,
    is_windows_startup_enabled,
    set_windows_startup,
)
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport
from src.ui.tray_icon import create_bowser_icon


class _InMemoryRegistryBackend:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_value(self, sub_key: str, value_name: str) -> str | None:
        return self.data.get((sub_key, value_name))

    def set_value(self, sub_key: str, value_name: str, value: str) -> None:
        self.data[(sub_key, value_name)] = value

    def delete_value(self, sub_key: str, value_name: str) -> bool:
        return self.data.pop((sub_key, value_name), None) is not None


def test_windows_startup_command_and_registry_roundtrip(tmp_path: Path) -> None:
    exe_path = tmp_path / "Bowser.exe"
    cmd_min = build_startup_command(executable_path=exe_path, start_minimized=True)
    cmd_vis = build_startup_command(executable_path=exe_path, start_minimized=False)
    assert cmd_min == f'"{exe_path.resolve()}" --minimized'
    assert cmd_vis == f'"{exe_path.resolve()}"'

    backend = _InMemoryRegistryBackend()
    assert is_windows_startup_enabled(reg_backend=backend) is False

    ok, msg = set_windows_startup(
        True,
        executable_path=exe_path,
        start_minimized=True,
        reg_backend=backend,
    )
    assert ok is True
    assert "--minimized" in msg
    assert is_windows_startup_enabled(reg_backend=backend) is True
    assert backend.get_value(STARTUP_REG_PATH, STARTUP_VALUE_NAME) == cmd_min

    ok_off, _ = set_windows_startup(False, reg_backend=backend)
    assert ok_off is True
    assert is_windows_startup_enabled(reg_backend=backend) is False


def test_bowser_icon_and_alt_f8_toggle_window_visibility(
    qapp,  # noqa: ANN001
    db: DatabaseManager,
    tmp_path: Path,
) -> None:
    icon = create_bowser_icon(64)
    assert not icon.isNull()
    assert not icon.pixmap(64, 64).isNull()

    service = BrowserService(BrowserRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        assert not win.windowIcon().isNull()
        assert win.isVisible() is True
        assert win.isMinimized() is False

        # Alt+F8 minimizes when no tray icon is attached (or hides to tray when attached)
        win.handle_action("toggle_window_visibility")
        assert win.isMinimized() is True or win.isVisible() is False

        # Second Alt+F8 restores and reveals the window
        win.handle_action("toggle_window_visibility")
        assert win.isVisible() is True
        assert win.isMinimized() is False
    finally:
        win.quit_application()
