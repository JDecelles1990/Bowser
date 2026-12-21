"""Runtime data directory resolution for Bowser."""

from __future__ import annotations

import os
from pathlib import Path


def resolve_data_dir(cli_data_dir: str | Path | None = None) -> Path:
    """Resolve runtime storage root (--data-dir override or %APPDATA%\\Bowser\\)."""
    if cli_data_dir is not None:
        return Path(cli_data_dir).expanduser().resolve()

    appdata = os.environ.get("APPDATA")
    if appdata:
        return (Path(appdata) / "Bowser").resolve()

    return (Path.home() / "AppData" / "Roaming" / "Bowser").resolve()


def db_file_path(data_dir: Path) -> Path:
    """Return the SQLite database path within the data directory."""
    return data_dir / "bowser.db"


def profiles_root_path(data_dir: Path) -> Path:
    """Return the Chromium profiles directory within the data directory."""
    return data_dir / "profiles"


def captures_root_path(data_dir: Path) -> Path:
    """Return the sanitized captures directory within the data directory."""
    return data_dir / "captures"


def handoff_root_path(data_dir: Path) -> Path:
    """Return the T-Notes handoff directory within the data directory."""
    return data_dir / "handoff"


def thumbnails_root_path(data_dir: Path) -> Path:
    """Return the tab thumbnails directory within the data directory."""
    return data_dir / "thumbnails"


def favicons_root_path(data_dir: Path) -> Path:
    """Return the tab favicons directory within the data directory."""
    return data_dir / "favicons"
