"""Offscreen tests for Pass 7 Downloads Manager (Ctrl+J) and settings persistence."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal

from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.repositories.downloads_repo import DownloadsRepository
from src.repositories.settings_repo import SettingsRepository
from src.services.browser_service import BrowserService
from src.services.downloads_service import (
    DownloadsService,
    resolve_unique_path,
    sanitize_filename,
)
from src.services.settings_service import SettingsService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


class _FakeDownloadRequest(QObject):
    """Duck-typed QWebEngineDownloadRequest double for offscreen tests."""

    receivedBytesChanged = Signal()
    totalBytesChanged = Signal()
    stateChanged = Signal(object)
    isPausedChanged = Signal(bool)

    def __init__(
        self,
        url: str,
        suggested_name: str,
        *,
        total_bytes: int = 1000,
        mime_type: str = "application/pdf",
    ) -> None:
        super().__init__()
        self._url = QUrl(url)
        self._suggested = suggested_name
        self._dir = ""
        self._filename = suggested_name
        self._mime = mime_type
        self._total = total_bytes
        self._received = 0
        self._state = "DownloadRequested"
        self._paused = False
        self.accepted = False
        self.cancelled = False

    def url(self) -> QUrl:
        return self._url

    def suggestedFileName(self) -> str:
        return self._suggested

    def downloadFileName(self) -> str:
        return self._filename

    def setDownloadDirectory(self, directory: str) -> None:
        self._dir = directory

    def setDownloadFileName(self, filename: str) -> None:
        self._filename = filename

    def mimeType(self) -> str:
        return self._mime

    def totalBytes(self) -> int:
        return self._total

    def receivedBytes(self) -> int:
        return self._received

    def state(self) -> str:
        return self._state

    def isPaused(self) -> bool:
        return self._paused

    def accept(self) -> None:
        self.accepted = True
        self._state = "DownloadInProgress"

    def pause(self) -> None:
        self._paused = True
        self.isPausedChanged.emit(True)

    def resume(self) -> None:
        self._paused = False
        self.isPausedChanged.emit(False)

    def cancel(self) -> None:
        self.cancelled = True
        self._state = "DownloadCancelled"
        self.stateChanged.emit(self._state)

    def emit_progress(self, received: int) -> None:
        self._received = received
        self.receivedBytesChanged.emit()

    def complete(self) -> None:
        self._received = self._total
        self._state = "DownloadCompleted"
        self.stateChanged.emit(self._state)


def test_migration_007_and_filename_sanitization_and_dedupe(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "dl7.db")
    try:
        assert 7 in apply_migrations(db)
        assert apply_migrations(db) == []
    finally:
        db.close()

    assert sanitize_filename('bad:name*with?"chars<>.pdf') == "bad_name_with__chars__.pdf"
    assert sanitize_filename("CON.txt").startswith("_CON")

    dl_dir = tmp_path / "downloads"
    dl_dir.mkdir()
    p0 = resolve_unique_path(dl_dir, "report.pdf")
    assert p0.name == "report.pdf"
    p0.write_bytes(b"first")

    p1 = resolve_unique_path(dl_dir, "report.pdf")
    assert p1.name == "report (1).pdf"
    p1.write_bytes(b"second")

    p2 = resolve_unique_path(dl_dir, "report.pdf")
    assert p2.name == "report (2).pdf"


def test_downloads_lifecycle_ephemeral_privacy_drawer_and_settings(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db = DatabaseManager(tmp_path / "bowser.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    service = BrowserService(BrowserRepository(db))
    settings_svc = SettingsService(SettingsRepository(db))
    dl_dir = tmp_path / "test_downloads"
    dl_svc = DownloadsService(
        DownloadsRepository(db),
        settings_svc,
        default_dir_override=dl_dir,
    )

    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        settings_service=settings_svc,
        downloads_service=dl_svc,
    )
    win.show()
    try:
        work = win.active_workspace()

        # 1. Persistent download lifecycle: accept -> progress -> pause -> resume -> complete
        req1 = _FakeDownloadRequest("https://example.com/spec.pdf", "spec.pdf", total_bytes=2000)
        rec1 = dl_svc.handle_download_request(req1, workspace_id=work.id, is_ephemeral=False)
        assert req1.accepted is True
        assert Path(rec1.file_path).parent == dl_dir.resolve()
        assert win.downloads_service.active_count() == 1

        req1.emit_progress(1000)
        assert dl_svc.pause(rec1.id) is True
        assert dl_svc.get_record(rec1.id).state == "paused"
        assert dl_svc.resume(rec1.id) is True
        assert dl_svc.get_record(rec1.id).state == "in_progress"

        req1.complete()
        done1 = dl_svc.get_record(rec1.id)
        assert done1 is not None and done1.state == "completed"
        assert done1.finished_at is not None

        # 2. Second download cancelled cleanly
        req2 = _FakeDownloadRequest("https://example.com/archive.zip", "archive.zip")
        rec2 = dl_svc.handle_download_request(req2, workspace_id=work.id, is_ephemeral=False)
        assert dl_svc.cancel(rec2.id) is True
        assert dl_svc.get_record(rec2.id).state == "cancelled"

        # 3. Ephemeral download stays strictly in memory (zero rows in SQLite `downloads`)
        ephem_req = _FakeDownloadRequest("https://secret.example/dump.bin", "dump.bin")
        ephem_rec = dl_svc.handle_download_request(ephem_req, workspace_id=None, is_ephemeral=True)
        assert ephem_rec.is_ephemeral is True
        assert ephem_rec.id < 0
        assert all(r.filename != "dump.bin" for r in dl_svc.repo.list_recent())
        assert any(r.filename == "dump.bin" for r in dl_svc.list_downloads())

        # 4. Ctrl+J & TopGlassPill 📥 toggle DownloadsDrawer; Esc closes; Clear Completed works
        win.handle_action("toggle_downloads")
        assert win.downloads_drawer.isVisible() is True
        assert win.downloads_drawer.row_count == 3

        win.downloads_drawer.clear_btn.click()
        assert win.downloads_drawer.row_count == 1  # only active ephemeral item remains
        assert all(r.state not in ("completed", "cancelled") for r in dl_svc.list_downloads())

        win.handle_action("dismiss_overlay")
        assert win.downloads_drawer.isVisible() is False

        win.top_pill.downloads_btn.click()
        assert win.downloads_drawer.isVisible() is True
        win.handle_action("toggle_downloads")
        assert win.downloads_drawer.isVisible() is False

        # 5. SettingsPage persists downloads_dir, autoscroll enabled, and max speed
        win.handle_action("open_settings")
        sp = win.settings_page
        custom_dl = tmp_path / "custom_dl"
        sp.downloads_dir_input.setText(str(custom_dl))
        sp._on_downloads_dir_edited()
        sp.autoscroll_enabled_cb.setChecked(False)
        sp.autoscroll_max_speed_spin.setValue(2200)
        assert settings_svc.get_downloads_dir() == custom_dl.resolve()
        assert settings_svc.get_autoscroll_enabled() is False
        assert settings_svc.get_autoscroll_max_speed() == 2200.0
        assert win.autoscroll_ctrl.enabled is False
        assert win.autoscroll_ctrl.config.max_speed == 2200.0
    finally:
        win.close()
        db.close()
