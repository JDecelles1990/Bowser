"""Shared offscreen pytest fixtures and Chromium-free guardrails."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterator

import pytest
from PySide6.QtWidgets import QApplication

from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide a session-wide offscreen QApplication."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture()
def db(tmp_path: Path) -> Iterator[DatabaseManager]:
    """Isolated temporary SQLite WAL database with migrations and defaults seeded."""
    manager = DatabaseManager(tmp_path / "bowser_test.db")
    apply_migrations(manager)
    seed_defaults_if_empty(manager)
    try:
        yield manager
    finally:
        manager.close()


@pytest.fixture()
def service(db: DatabaseManager) -> BrowserService:
    """BrowserService bound to the isolated temporary test database."""
    return BrowserService(BrowserRepository(db))


@pytest.fixture(autouse=True)
def assert_no_qtwebengine_imported() -> Iterator[None]:
    """Ensure offscreen tests never import QtWebEngine or spawn QtWebEngineProcess."""
    yield
    assert "PySide6.QtWebEngineWidgets" not in sys.modules
    assert "PySide6.QtWebEngineCore" not in sys.modules
