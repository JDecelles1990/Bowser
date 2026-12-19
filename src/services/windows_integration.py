"""Windows Startup registry helper (`HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Protocol

from src.core.paths import bundle_root

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "Bowser"


class RegistryBackendProtocol(Protocol):
    """Protocol abstracting HKCU registry read/write/delete for offscreen tests."""

    def get_value(self, sub_key: str, value_name: str) -> str | None: ...

    def set_value(self, sub_key: str, value_name: str, value: str) -> None: ...

    def delete_value(self, sub_key: str, value_name: str) -> bool: ...


class _WinRegHkcuBackend:
    """Default Windows HKCU registry backend via stdlib `winreg`."""

    def get_value(self, sub_key: str, value_name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_key, 0, winreg.KEY_READ) as key:
                val, _kind = winreg.QueryValueEx(key, value_name)
                return str(val)
        except FileNotFoundError:
            return None

    def set_value(self, sub_key: str, value_name: str, value: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub_key) as key:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, value)

    def delete_value(self, sub_key: str, value_name: str) -> bool:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, sub_key, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, value_name)
                return True
        except FileNotFoundError:
            return False


def build_startup_command(
    executable_path: Path | None = None,
    *,
    start_minimized: bool = True,
) -> str:
    """Build the command line stored in HKCU Run for starting Bowser at login."""
    flag = " --minimized" if start_minimized else ""
    if executable_path is not None:
        return f'"{Path(executable_path).resolve()}"{flag}'

    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"{flag}'

    compiled_exe = bundle_root() / "dist" / "Bowser" / "Bowser.exe"
    if compiled_exe.exists():
        return f'"{compiled_exe.resolve()}"{flag}'

    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else py_exe
    return f'"{launcher}" -m src.main{flag}'


def is_windows_startup_enabled(
    *,
    reg_backend: RegistryBackendProtocol | Any | None = None,
) -> bool:
    """Return True if Bowser is registered in HKCU Run."""
    if reg_backend is None and sys.platform != "win32":
        return False
    backend = reg_backend or _WinRegHkcuBackend()
    try:
        val = backend.get_value(STARTUP_REG_PATH, STARTUP_VALUE_NAME)
        return bool(val and val.strip())
    except OSError:
        return False


def set_windows_startup(
    enabled: bool,
    *,
    executable_path: Path | None = None,
    start_minimized: bool = True,
    reg_backend: RegistryBackendProtocol | Any | None = None,
) -> tuple[bool, str]:
    """Enable or disable starting Bowser at Windows login under HKCU Run."""
    if reg_backend is None and sys.platform != "win32":
        return False, "Windows Startup registration is only supported on Windows."

    backend = reg_backend or _WinRegHkcuBackend()
    try:
        if enabled:
            cmd = build_startup_command(
                executable_path=executable_path,
                start_minimized=start_minimized,
            )
            backend.set_value(STARTUP_REG_PATH, STARTUP_VALUE_NAME, cmd)
            return True, f"Windows Startup enabled: {cmd}"

        backend.delete_value(STARTUP_REG_PATH, STARTUP_VALUE_NAME)
        return True, "Windows Startup disabled."
    except OSError as exc:
        return False, f"Failed to update Windows Startup: {exc}"
