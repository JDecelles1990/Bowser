"""Decoupled outbound T-Notes handoff service (QClipboard + Bowser handoff sidecars)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from src.core.models import CaptureArtifact
from src.database.paths import handoff_root_path
from src.services.capture_service import atomic_write_bytes

_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_slug(text: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("_", (text or "").strip()).strip("._-")
    return (cleaned[:40] if cleaned else "capture").lower()


@dataclass(frozen=True, slots=True)
class HandoffResult:
    """Paths and clipboard status produced by an outbound handoff operation."""

    jpg_path: Path
    json_path: Path
    copied_to_clipboard: bool


class HandoffService:
    """Publishes sanitized evidence to `QClipboard` and `<data_dir>/handoff/`.

    Strictly decoupled: never reads, writes, or imports from `C:\\Dev\\T-Notes\\` or
    `%APPDATA%\\T-Notes\\`.
    """

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.handoff_dir = handoff_root_path(self.data_dir)

    def write_handoff_bundle(
        self,
        artifact: CaptureArtifact,
        *,
        summary: str | None = None,
    ) -> tuple[Path, Path]:
        """Atomically write timestamped `.jpg` + `.json` metadata sidecar into `handoff/`."""
        self.handoff_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        slug = _safe_slug(artifact.domain or "page")
        stem = f"{stamp}_{slug}"

        jpg_path = self.handoff_dir / f"{stem}.jpg"
        json_path = self.handoff_dir / f"{stem}.json"

        atomic_write_bytes(jpg_path, artifact.jpeg_bytes)

        sidecar = {
            "url": artifact.url,
            "title": artifact.title,
            "workspace": artifact.workspace_name,
            "domain": artifact.domain,
            "captured_at": artifact.captured_at_local,
            "captured_at_utc": artifact.captured_at_utc,
            "redacted": artifact.redacted,
            "image_file": jpg_path.name,
            "width": artifact.width,
            "height": artifact.height,
        }
        if summary:
            sidecar["summary"] = summary

        atomic_write_bytes(
            json_path,
            (json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
        )
        return jpg_path, json_path

    @staticmethod
    def copy_jpeg_to_clipboard(jpeg_bytes: bytes) -> bool:
        """Place an 85% JPEG image on the system clipboard ready for T-Notes paste."""
        clipboard = QApplication.clipboard()
        if clipboard is None or not jpeg_bytes:
            return False
        img = QImage.fromData(jpeg_bytes, "JPG")
        if img.isNull():
            return False
        mime = QMimeData()
        mime.setImageData(img)
        mime.setData("image/jpeg", jpeg_bytes)
        clipboard.setMimeData(mime)
        return True

    @staticmethod
    def copy_text_to_clipboard(text: str) -> bool:
        """Place Markdown citation or text onto the system clipboard."""
        clipboard = QApplication.clipboard()
        if clipboard is None or not text:
            return False
        clipboard.setText(text)
        return True

    def handoff_capture(
        self,
        artifact: CaptureArtifact,
        *,
        summary: str | None = None,
        copy_image: bool = True,
    ) -> HandoffResult:
        """Write handoff `.jpg` + `.json` sidecar and optionally copy image to clipboard."""
        jpg_path, json_path = self.write_handoff_bundle(artifact, summary=summary)
        copied = self.copy_jpeg_to_clipboard(artifact.jpeg_bytes) if copy_image else False
        return HandoffResult(
            jpg_path=jpg_path,
            json_path=json_path,
            copied_to_clipboard=copied,
        )
