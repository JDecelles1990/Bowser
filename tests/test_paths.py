"""Tests for frozen (PyInstaller sys._MEIPASS) and dev asset path resolution."""

from __future__ import annotations

import sys
from pathlib import Path

from src.core.paths import bundle_root, is_frozen, resolve_asset


def test_dev_bundle_root_and_resolve_asset() -> None:
    assert is_frozen() is False
    root = bundle_root()
    assert (root / "pyproject.toml").exists()
    assert resolve_asset("src", "main.py").exists()


def test_frozen_bundle_root_uses_sys_meipass(monkeypatch, tmp_path: Path) -> None:  # noqa: ANN001
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert is_frozen() is True
    assert bundle_root() == tmp_path.resolve()
    assert resolve_asset("PySide6", "resources", "icudtl.dat") == (
        tmp_path.resolve() / "PySide6" / "resources" / "icudtl.dat"
    )
