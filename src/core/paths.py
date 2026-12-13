"""Frozen (PyInstaller) and development asset path resolution (pure Python)."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller frozen bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def bundle_root() -> Path:
    """Return `sys._MEIPASS` when frozen or the repository root in development."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parents[2]


def resolve_asset(*parts: str) -> Path:
    """Resolve an asset path relative to the active bundle or repository root."""
    return bundle_root().joinpath(*parts)
