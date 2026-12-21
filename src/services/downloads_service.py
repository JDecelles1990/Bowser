"""Downloads lifecycle service (QtCore/QtGui only, zero QtWebEngine imports)."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from src.core.models import DownloadRecord, DownloadState
from src.repositories.downloads_repo import DownloadsRepository
from src.services.settings_service import SettingsService

_INVALID_WIN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_PROGRESS_DB_THROTTLE_S = 0.20


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_filename(name: str, fallback: str = "download") -> str:
    """Sanitize a filename safely for Windows filesystems."""
    raw = unquote((name or "").strip()).replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _INVALID_WIN_CHARS_RE.sub("_", raw).strip(" .")
    if not cleaned:
        return fallback

    p = Path(cleaned)
    stem = p.stem.strip(" .")
    suffix = p.suffix.strip()
    if stem.upper() in _RESERVED_WIN_NAMES:
        stem = f"_{stem}"
    if not stem:
        stem = fallback
    max_stem = max(8, 180 - len(suffix))
    stem = stem[:max_stem]
    return f"{stem}{suffix}"


def resolve_unique_path(
    directory: Path,
    filename: str,
    *,
    reserved_paths: set[str] | None = None,
) -> Path:
    """Return a non-colliding file path (`name.ext`, `name (1).ext`, `name (2).ext`)."""
    safe = sanitize_filename(filename)
    base_dir = Path(directory)
    p = Path(safe)
    stem = p.stem
    suffix = p.suffix

    reserved = {str(Path(r).resolve()).lower() for r in (reserved_paths or set())}
    candidate = base_dir / safe
    idx = 1
    while candidate.exists() or str(candidate.resolve()).lower() in reserved:
        candidate = base_dir / f"{stem} ({idx}){suffix}"
        idx += 1
    return candidate


def format_bytes(num_bytes: int) -> str:
    """Format byte counts into concise human-readable units."""
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.0f} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def format_speed(bytes_per_sec: float) -> str:
    """Format download throughput into concise units."""
    if bytes_per_sec <= 0:
        return ""
    return f"{format_bytes(int(bytes_per_sec))}/s"


def _map_download_state(raw_state: Any, *, is_paused: bool = False) -> DownloadState:
    if is_paused:
        return "paused"
    name = getattr(raw_state, "name", None)
    token = (name if isinstance(name, str) else str(raw_state)).lower()
    if "completed" in token:
        return "completed"
    if "cancelled" in token or "canceled" in token:
        return "cancelled"
    if "interrupted" in token or "error" in token or "failed" in token:
        return "interrupted"
    if "paused" in token:
        return "paused"
    if "requested" in token:
        return "requested"
    return "in_progress"


def _extract_url_str(raw_url: Any) -> str:
    if raw_url is None:
        return ""
    if hasattr(raw_url, "toString") and callable(raw_url.toString):
        return str(raw_url.toString())
    return str(raw_url)


def _guess_filename_from_request(request: Any, url_str: str) -> str:
    for attr in ("suggestedFileName", "downloadFileName"):
        fn = getattr(request, attr, None)
        if callable(fn):
            val = str(fn() or "").strip()
            if val:
                return val
    try:
        tail = unquote(urlsplit(url_str).path.rsplit("/", 1)[-1]).strip()
        if tail:
            return tail
    except Exception:
        pass
    return "download"


class DownloadsService(QObject):
    """Coordinates download path resolution, request lifecycle, speed tracking, and privacy."""

    downloads_changed = Signal()
    download_started = Signal(object)
    download_finished = Signal(object)

    def __init__(
        self,
        repo: DownloadsRepository,
        settings: SettingsService,
        *,
        default_dir_override: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.repo = repo
        self.settings = settings
        self._default_dir_override = Path(default_dir_override).resolve() if default_dir_override else None
        self._live_requests: dict[int, Any] = {}
        self._ephemeral_records: dict[int, DownloadRecord] = {}
        self._ephemeral_seq: int = 0
        self._speeds: dict[int, float] = {}
        self._trackers: dict[int, tuple[float, int, float]] = {}

    def target_directory(self) -> Path:
        if self._default_dir_override is not None:
            return self._default_dir_override
        return self.settings.get_downloads_dir()

    def _reserved_active_paths(self) -> set[str]:
        reserved: set[str] = set()
        for did in list(self._live_requests.keys()):
            rec = self.get_record(did)
            if rec is not None and rec.state in ("requested", "in_progress", "paused"):
                reserved.add(rec.file_path)
        return reserved

    def handle_download_request(
        self,
        request: Any,
        *,
        workspace_id: int | None = None,
        is_ephemeral: bool = False,
        target_dir: Path | None = None,
    ) -> DownloadRecord:
        """Accept a QWebEngineDownloadRequest (or duck-typed stub) and track its lifecycle."""
        url_str = _extract_url_str(request.url() if callable(getattr(request, "url", None)) else "")
        suggested = _guess_filename_from_request(request, url_str)
        dest_dir = Path(target_dir).resolve() if target_dir is not None else self.target_directory()
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = resolve_unique_path(
            dest_dir,
            suggested,
            reserved_paths=self._reserved_active_paths(),
        )

        if callable(getattr(request, "setDownloadDirectory", None)):
            request.setDownloadDirectory(str(dest_path.parent))
        if callable(getattr(request, "setDownloadFileName", None)):
            request.setDownloadFileName(dest_path.name)

        mime_type = str(request.mimeType() or "") if callable(getattr(request, "mimeType", None)) else ""
        total_bytes = max(0, int(request.totalBytes())) if callable(getattr(request, "totalBytes", None)) else 0
        received_bytes = (
            max(0, int(request.receivedBytes()))
            if callable(getattr(request, "receivedBytes", None))
            else 0
        )

        now_iso = _utc_now_iso()
        if is_ephemeral:
            self._ephemeral_seq -= 1
            record = DownloadRecord(
                id=self._ephemeral_seq,
                filename=dest_path.name,
                url=url_str,
                file_path=str(dest_path),
                mime_type=mime_type,
                total_bytes=total_bytes,
                received_bytes=received_bytes,
                state="in_progress",
                workspace_id=workspace_id,
                started_at=now_iso,
                finished_at=None,
                is_ephemeral=True,
                speed_bytes_per_sec=0.0,
            )
            self._ephemeral_records[record.id] = record
        else:
            record = self.repo.insert(
                filename=dest_path.name,
                url=url_str,
                file_path=str(dest_path),
                mime_type=mime_type,
                total_bytes=total_bytes,
                received_bytes=received_bytes,
                state="in_progress",
                workspace_id=workspace_id,
                started_at=now_iso,
            )

        did = record.id
        now_mono = time.monotonic()
        self._live_requests[did] = request
        self._trackers[did] = (now_mono, received_bytes, now_mono)
        self._speeds[did] = 0.0

        self._connect_request_signals(did, request)
        if callable(getattr(request, "accept", None)):
            request.accept()

        self.download_started.emit(record)
        self.downloads_changed.emit()
        return record

    def _connect_request_signals(self, did: int, request: Any) -> None:
        for sig_name, slot in (
            ("receivedBytesChanged", lambda d=did: self._on_progress_changed(d)),
            ("totalBytesChanged", lambda d=did: self._on_progress_changed(d)),
            ("stateChanged", lambda _state=None, d=did: self._on_state_changed(d)),
            ("isPausedChanged", lambda _paused=None, d=did: self._on_state_changed(d)),
        ):
            sig = getattr(request, sig_name, None)
            if sig is not None and callable(getattr(sig, "connect", None)):
                sig.connect(slot)

    def _read_request_metrics(self, request: Any) -> tuple[int, int, bool, Any]:
        recv = max(0, int(request.receivedBytes())) if callable(getattr(request, "receivedBytes", None)) else 0
        total = max(0, int(request.totalBytes())) if callable(getattr(request, "totalBytes", None)) else 0
        paused = bool(request.isPaused()) if callable(getattr(request, "isPaused", None)) else False
        raw_state = request.state() if callable(getattr(request, "state", None)) else "in_progress"
        return recv, total, paused, raw_state

    def _on_progress_changed(self, did: int) -> None:
        req = self._live_requests.get(did)
        if req is None:
            return
        recv, total, _paused, _raw = self._read_request_metrics(req)
        now = time.monotonic()
        last_ts, last_bytes, last_write_ts = self._trackers.get(did, (now, recv, now))
        dt = now - last_ts
        if dt >= 0.05:
            speed = max(0.0, (recv - last_bytes) / dt)
            self._speeds[did] = speed
            last_ts = now
            last_bytes = recv

        ephem = self._ephemeral_records.get(did)
        if ephem is not None:
            ephem.received_bytes = recv
            ephem.total_bytes = total
            ephem.speed_bytes_per_sec = self._speeds.get(did, 0.0)
            self._trackers[did] = (last_ts, last_bytes, now)
            self.downloads_changed.emit()
            return

        if (now - last_write_ts) >= _PROGRESS_DB_THROTTLE_S or (total > 0 and recv >= total):
            self.repo.update_progress(did, recv, total)
            last_write_ts = now
            self.downloads_changed.emit()
        self._trackers[did] = (last_ts, last_bytes, last_write_ts)

    def _on_state_changed(self, did: int) -> None:
        req = self._live_requests.get(did)
        if req is None:
            return
        recv, total, paused, raw_state = self._read_request_metrics(req)
        new_state = _map_download_state(raw_state, is_paused=paused)
        terminal = new_state in ("completed", "cancelled", "interrupted")
        finished_at = _utc_now_iso() if terminal else None

        if terminal:
            self._speeds[did] = 0.0
            self._live_requests.pop(did, None)
            self._trackers.pop(did, None)

        ephem = self._ephemeral_records.get(did)
        if ephem is not None:
            ephem.state = new_state
            ephem.received_bytes = recv
            ephem.total_bytes = total
            ephem.speed_bytes_per_sec = 0.0 if terminal else self._speeds.get(did, 0.0)
            if finished_at is not None:
                ephem.finished_at = finished_at
            updated: DownloadRecord | None = ephem
        else:
            updated = self.repo.update_state(
                did,
                new_state,
                received_bytes=recv,
                total_bytes=total,
                finished_at=finished_at,
            )

        if terminal and updated is not None:
            self.download_finished.emit(updated)
        self.downloads_changed.emit()

    def get_record(self, download_id: int) -> DownloadRecord | None:
        if download_id in self._ephemeral_records:
            return self._ephemeral_records[download_id]
        return self.repo.get(download_id)

    def list_downloads(self, limit: int = 100) -> list[DownloadRecord]:
        items: list[DownloadRecord] = [
            *self._ephemeral_records.values(),
            *self.repo.list_recent(limit=limit),
        ]
        for rec in items:
            rec.speed_bytes_per_sec = self._speeds.get(rec.id, 0.0)
        items.sort(key=lambda r: (r.started_at, r.id), reverse=True)
        return items[:limit]

    def active_count(self) -> int:
        return sum(
            1
            for rec in self.list_downloads(limit=200)
            if rec.state in ("requested", "in_progress", "paused")
        )

    def pause(self, download_id: int) -> bool:
        req = self._live_requests.get(download_id)
        if req is None or not callable(getattr(req, "pause", None)):
            return False
        req.pause()
        self._speeds[download_id] = 0.0
        self._on_state_changed(download_id)
        return True

    def resume(self, download_id: int) -> bool:
        req = self._live_requests.get(download_id)
        if req is None or not callable(getattr(req, "resume", None)):
            return False
        req.resume()
        self._on_state_changed(download_id)
        return True

    def cancel(self, download_id: int) -> bool:
        req = self._live_requests.get(download_id)
        if req is None or not callable(getattr(req, "cancel", None)):
            return False
        req.cancel()
        self._on_state_changed(download_id)
        return True

    def remove(self, download_id: int) -> bool:
        self._live_requests.pop(download_id, None)
        self._trackers.pop(download_id, None)
        self._speeds.pop(download_id, None)
        if download_id in self._ephemeral_records:
            del self._ephemeral_records[download_id]
            self.downloads_changed.emit()
            return True
        removed = self.repo.delete_item(download_id)
        if removed:
            self.downloads_changed.emit()
        return removed

    def clear_completed(self) -> int:
        ephem_removed = 0
        for did in [
            k
            for k, r in self._ephemeral_records.items()
            if r.state in ("completed", "cancelled", "interrupted")
        ]:
            del self._ephemeral_records[did]
            self._speeds.pop(did, None)
            ephem_removed += 1
        db_removed = self.repo.clear_completed()
        total = ephem_removed + db_removed
        if total > 0:
            self.downloads_changed.emit()
        return total

    def register_completed_file(
        self,
        file_path: Path,
        *,
        url: str,
        workspace_id: int | None = None,
        is_ephemeral: bool = False,
        mime_type: str = "application/pdf",
    ) -> DownloadRecord:
        """Record an already-written output file (e.g. Print-to-PDF) in Downloads history."""
        p = Path(file_path).resolve()
        try:
            size = int(p.stat().st_size) if p.is_file() else 0
        except OSError:
            size = 0
        now_iso = _utc_now_iso()
        if is_ephemeral:
            self._ephemeral_seq -= 1
            record = DownloadRecord(
                id=self._ephemeral_seq,
                filename=p.name,
                url=url,
                file_path=str(p),
                mime_type=mime_type,
                total_bytes=size,
                received_bytes=size,
                state="completed",
                workspace_id=workspace_id,
                started_at=now_iso,
                finished_at=now_iso,
                is_ephemeral=True,
                speed_bytes_per_sec=0.0,
            )
            self._ephemeral_records[record.id] = record
        else:
            record = self.repo.insert(
                filename=p.name,
                url=url,
                file_path=str(p),
                mime_type=mime_type,
                total_bytes=size,
                received_bytes=size,
                state="completed",
                workspace_id=workspace_id,
                started_at=now_iso,
            )
            updated = self.repo.update_state(
                record.id,
                "completed",
                received_bytes=size,
                total_bytes=size,
                finished_at=now_iso,
            )
            if updated is not None:
                record = updated
        self.download_finished.emit(record)
        self.downloads_changed.emit()
        return record

    def open_file(self, path: str | Path) -> bool:
        p = Path(path)
        if not p.is_file():
            return False
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))

    def reveal_in_explorer(self, path: str | Path) -> bool:
        p = Path(path)
        if sys.platform == "win32":
            try:
                if p.is_file():
                    subprocess.Popen(["explorer", f"/select,{p}"])
                elif p.parent.is_dir():
                    subprocess.Popen(["explorer", str(p.parent)])
                else:
                    return False
                return True
            except OSError:
                return False
        target = p.parent if p.is_file() else p
        if not target.is_dir():
            return False
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))))
