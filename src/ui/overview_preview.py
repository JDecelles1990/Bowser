"""Chromium-free Overview Page UI preview using isolated temporary storage."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src import APP_NAME
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.paths import db_file_path
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.repositories.shield_repo import ShieldRepository
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.browser_service import BrowserService
from src.services.shield_service import ShieldService
from src.services.web_memory_service import WebMemoryService
from src.ui.main_window import MainWindow
from src.ui.shortcut_filter import GlobalInputFilter
from src.ui.stub_viewport import StubViewport


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bowser Chromium-free Overview UI preview")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--auto-close-ms", type=int, default=0)
    args = parser.parse_args(argv)

    temp_ctx = None
    if args.data_dir is not None:
        preview_dir = args.data_dir.expanduser().resolve()
        preview_dir.mkdir(parents=True, exist_ok=True)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="bowser_preview_")
        preview_dir = Path(temp_ctx.name)

    try:
        db = DatabaseManager(db_file_path(preview_dir))
        apply_migrations(db)
        seed_defaults_if_empty(db)

        repo = BrowserRepository(db)
        service = BrowserService(repo)
        if not service.list_workspaces("ephemeral"):
            ephem = service.create_ephemeral_workspace("Bug Triage", "https://github.com/issues")
            service.open_tab(ephem.id, "https://docs.python.org/3/", "Python Docs")

        registry = ShortcutRegistry()
        app = QApplication.instance() or QApplication(sys.argv)
        if isinstance(app, QApplication):
            app.setApplicationName(APP_NAME)

        window = MainWindow(
            service=service,
            shortcut_registry=registry,
            viewport_factory=lambda pk, eph, mode: StubViewport(
                pk, is_ephemeral=eph, view_mode=mode
            ),
            profile_manager=None,
            shield_service=ShieldService(ShieldRepository(db)),
            web_memory_service=WebMemoryService(WebMemoryRepository(db)),
            ollama_client=None,
            auto_probe_ollama=False,
            start_in_overview=True,
        )

        input_filter = GlobalInputFilter(
            registry=registry,
            main_window=window,
            pointer_callback=window.handle_pointer_sample,
            parent=app,
        )
        input_filter.action_triggered.connect(window.handle_action)
        app.installEventFilter(input_filter)

        window.show()
        if args.auto_close_ms > 0:
            QTimer.singleShot(args.auto_close_ms, window.close)

        exit_code = app.exec()
        db.close()
        return exit_code
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
