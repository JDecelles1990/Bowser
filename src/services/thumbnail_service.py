"""Pillow-backed tab thumbnail and favicon persistence service (Qt-free)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

from PIL import Image

from src.core.models import Tab, Workspace
from src.database.paths import favicons_root_path, thumbnails_root_path
from src.repositories.browser_repository import BrowserRepository

THUMB_SIZE = (320, 180)
THUMB_QUALITY = 80
FAVICON_SIZE = 32
_MEDIA_FILE_RE = re.compile(r"^tab_(\d+)\.(jpg|png)$")


def _atomic_write_bytes(target_path: Path, data: bytes) -> Path:
    """Atomically write bytes via temporary sibling file and `os.replace`."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, target_path)
    return target_path


def _unlink_safe(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        if path.is_file():
            path.unlink()
            return True
    except OSError:
        return False
    return False


def _is_skippable_url(url: str) -> bool:
    lowered = (url or "").strip().lower()
    return not lowered or lowered.startswith("about:")


def encode_thumbnail(raw_image_bytes: bytes) -> bytes:
    """Center-crop ('cover') an image to 16:9, resize to 320x180, and encode as 80% JPEG."""
    if not raw_image_bytes:
        raise ValueError("Thumbnail image bytes cannot be empty")

    with Image.open(BytesIO(raw_image_bytes)) as src:
        img = src.convert("RGB")

    w, h = img.size
    if w <= 0 or h <= 0:
        raise ValueError("Thumbnail image has invalid dimensions")

    target_w, target_h = THUMB_SIZE
    target_ratio = target_w / target_h
    src_ratio = w / h

    if src_ratio > target_ratio:
        crop_w = max(1, int(round(h * target_ratio)))
        left = (w - crop_w) // 2
        img = img.crop((left, 0, left + crop_w, h))
    elif src_ratio < target_ratio:
        crop_h = max(1, int(round(w / target_ratio)))
        top = (h - crop_h) // 2
        img = img.crop((0, top, w, top + crop_h))

    resized = img.resize(THUMB_SIZE, Image.Resampling.LANCZOS)
    buf = BytesIO()
    resized.save(buf, format="JPEG", quality=THUMB_QUALITY, optimize=True)
    return buf.getvalue()


def encode_favicon(raw_image_bytes: bytes) -> bytes:
    """Resize a favicon image to 32x32 RGBA PNG bytes."""
    if not raw_image_bytes:
        raise ValueError("Favicon image bytes cannot be empty")

    with Image.open(BytesIO(raw_image_bytes)) as src:
        img = src.convert("RGBA")

    w, h = img.size
    if w <= 0 or h <= 0:
        raise ValueError("Favicon image has invalid dimensions")

    resized = img.resize((FAVICON_SIZE, FAVICON_SIZE), Image.Resampling.LANCZOS)
    buf = BytesIO()
    resized.save(buf, format="PNG")
    return buf.getvalue()


class ThumbnailService:
    """Manages tab thumbnails and favicons with in-memory privacy for ephemeral/excluded URLs."""

    def __init__(
        self,
        repo: BrowserRepository,
        data_dir: Path,
        *,
        is_private: Callable[[str, bool], bool] | None = None,
    ) -> None:
        self.repo = repo
        self.data_dir = data_dir.resolve()
        self._is_private = is_private
        self.thumbnails_dir = thumbnails_root_path(self.data_dir)
        self.favicons_dir = favicons_root_path(self.data_dir)
        self._mem_thumbs: dict[int, bytes] = {}
        self._mem_favicons: dict[int, bytes] = {}

    def _should_keep_in_memory(self, tab: Tab, ws: Workspace | None) -> bool:
        if ws is None or ws.kind == "ephemeral":
            return True
        if self._is_private is not None and self._is_private(tab.url, False):
            return True
        return False

    def store_thumbnail(self, tab_id: int, png_bytes: bytes) -> bool:
        """Encode and store a tab thumbnail in memory (private/ephemeral) or on disk."""
        if not png_bytes:
            return False
        tab = self.repo.get_tab(tab_id)
        if tab is None or _is_skippable_url(tab.url):
            return False
        try:
            jpeg_bytes = encode_thumbnail(png_bytes)
        except (OSError, ValueError):
            return False

        ws = self.repo.get_workspace(tab.workspace_id)
        target = self.thumbnails_dir / f"tab_{tab_id}.jpg"
        if self._should_keep_in_memory(tab, ws):
            self._mem_thumbs[tab_id] = jpeg_bytes
            _unlink_safe(target)
            if tab.thumbnail_path:
                _unlink_safe(Path(tab.thumbnail_path))
                self.repo.update_tab(tab_id, thumbnail_path="")
            return True

        _atomic_write_bytes(target, jpeg_bytes)
        self._mem_thumbs.pop(tab_id, None)
        self.repo.update_tab(tab_id, thumbnail_path=str(target))
        return True

    def store_favicon(self, tab_id: int, png_bytes: bytes) -> bool:
        """Encode and store a tab favicon in memory (private/ephemeral) or on disk."""
        if not png_bytes:
            return False
        tab = self.repo.get_tab(tab_id)
        if tab is None or _is_skippable_url(tab.url):
            return False
        try:
            icon_bytes = encode_favicon(png_bytes)
        except (OSError, ValueError):
            return False

        ws = self.repo.get_workspace(tab.workspace_id)
        target = self.favicons_dir / f"tab_{tab_id}.png"
        if self._should_keep_in_memory(tab, ws):
            self._mem_favicons[tab_id] = icon_bytes
            _unlink_safe(target)
            if tab.favicon_path:
                _unlink_safe(Path(tab.favicon_path))
                self.repo.update_tab(tab_id, favicon_path="")
            return True

        _atomic_write_bytes(target, icon_bytes)
        self._mem_favicons.pop(tab_id, None)
        self.repo.update_tab(tab_id, favicon_path=str(target))
        return True

    def get_thumbnail_bytes(self, tab_id: int) -> bytes | None:
        """Return cached thumbnail JPEG bytes (memory first, then disk)."""
        mem = self._mem_thumbs.get(tab_id)
        if mem is not None:
            return mem
        tab = self.repo.get_tab(tab_id)
        if tab is None or not tab.thumbnail_path:
            return None
        path = Path(tab.thumbnail_path)
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError:
            return None

    def get_favicon_bytes(self, tab_id: int) -> bytes | None:
        """Return cached favicon PNG bytes (memory first, then disk)."""
        mem = self._mem_favicons.get(tab_id)
        if mem is not None:
            return mem
        tab = self.repo.get_tab(tab_id)
        if tab is None or not tab.favicon_path:
            return None
        path = Path(tab.favicon_path)
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError:
            return None

    def discard_tab(self, tab_id: int) -> None:
        """Delete memory and disk thumbnail/favicon artifacts for a tab and clear DB paths."""
        self._mem_thumbs.pop(tab_id, None)
        self._mem_favicons.pop(tab_id, None)

        tab = self.repo.get_tab(tab_id)
        if tab is not None:
            if tab.thumbnail_path:
                _unlink_safe(Path(tab.thumbnail_path))
            if tab.favicon_path:
                _unlink_safe(Path(tab.favicon_path))
        _unlink_safe(self.thumbnails_dir / f"tab_{tab_id}.jpg")
        _unlink_safe(self.favicons_dir / f"tab_{tab_id}.png")

        if tab is not None and (tab.thumbnail_path or tab.favicon_path):
            self.repo.update_tab(tab_id, thumbnail_path="", favicon_path="")

    def discard_workspace(self, workspace_id: int) -> None:
        """Discard thumbnail and favicon artifacts for every tab in a workspace."""
        for tab in self.repo.list_tabs(workspace_id):
            self.discard_tab(tab.id)

    def purge_orphans(self) -> int:
        """Remove thumbnail/favicon files belonging to closed or ephemeral tabs."""
        ws_by_id = {w.id: w for w in self.repo.list_workspaces()}
        all_tabs = self.repo.list_all_tabs()
        live_persistent_ids: set[int] = set()

        for tab in all_tabs:
            ws = ws_by_id.get(tab.workspace_id)
            if ws is not None and ws.kind != "ephemeral":
                live_persistent_ids.add(tab.id)
            elif tab.thumbnail_path or tab.favicon_path:
                if tab.thumbnail_path:
                    _unlink_safe(Path(tab.thumbnail_path))
                if tab.favicon_path:
                    _unlink_safe(Path(tab.favicon_path))
                self.repo.update_tab(tab.id, thumbnail_path="", favicon_path="")

        removed = 0
        for directory in (self.thumbnails_dir, self.favicons_dir):
            if not directory.is_dir():
                continue
            for entry in directory.iterdir():
                if not entry.is_file():
                    continue
                match = _MEDIA_FILE_RE.match(entry.name)
                if match is None:
                    continue
                tid = int(match.group(1))
                if tid not in live_persistent_ids:
                    if _unlink_safe(entry):
                        removed += 1
        return removed
