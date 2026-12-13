"""Sanitized evidence capture, CSS-blur redaction lifecycle, and 85% JPEG Pillow pipeline."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QTimer

from src.core.models import CaptureArtifact
from src.core.redaction import build_apply_redaction_js, build_clear_redaction_js
from src.core.viewport import ViewportProtocol, extract_hostname
from src.database.paths import captures_root_path
from src.repositories.redaction_repo import RedactionRepository

JPEG_QUALITY = 85
FOOTER_HEIGHT_PX = 36
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_slug(text: str, fallback: str = "page") -> str:
    cleaned = _SAFE_NAME_RE.sub("_", (text or "").strip()).strip("._-")
    return (cleaned[:48] if cleaned else fallback).lower()


def atomic_write_bytes(target_path: Path, data: bytes) -> Path:
    """Atomically write bytes via temporary sibling file and `os.replace`."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, target_path)
    return target_path


def stamp_and_encode_jpeg(
    raw_image_bytes: bytes,
    *,
    domain: str,
    workspace_name: str,
    captured_at_local: str,
    captured_at_utc: str,
    redacted: bool,
    quality: int = JPEG_QUALITY,
) -> tuple[bytes, int, int]:
    """Composite a dark metadata footer onto captured pixels and encode at 85% JPEG."""
    if not raw_image_bytes:
        raise ValueError("Captured viewport image bytes cannot be empty")

    with Image.open(BytesIO(raw_image_bytes)) as src:
        base = src.convert("RGB")

    width, height = base.size
    out_height = height + FOOTER_HEIGHT_PX
    canvas = Image.new("RGB", (width, out_height), (11, 14, 23))
    canvas.paste(base, (0, 0))

    draw = ImageDraw.Draw(canvas)
    border_color = (16, 185, 129) if redacted else (0, 229, 255)
    draw.line([(0, height), (width, height)], fill=border_color, width=2)

    font = ImageFont.load_default()
    host_label = domain or "about:blank"
    meta_text = f"{host_label}  |  {workspace_name}  |  {captured_at_local} ({captured_at_utc})"

    if redacted:
        badge_text = "[REDACTED]"
        bbox = draw.textbbox((0, 0), badge_text, font=font)
        badge_w = (bbox[2] - bbox[0]) + 16
        badge_x1 = max(10, width - badge_w - 10)
        badge_y1 = height + 7
        badge_x2 = max(badge_x1 + 20, width - 10)
        badge_y2 = out_height - 7
        draw.rounded_rectangle(
            [badge_x1, badge_y1, badge_x2, badge_y2],
            radius=5,
            fill=(16, 65, 52),
            outline=(16, 185, 129),
            width=1,
        )
        draw.text((badge_x1 + 8, height + 11), badge_text, fill=(209, 250, 229), font=font)
        max_meta_chars = max(24, (badge_x1 - 24) // 6)
    else:
        max_meta_chars = max(24, (width - 24) // 6)

    clipped_meta = (
        meta_text if len(meta_text) <= max_meta_chars else meta_text[: max_meta_chars - 3] + "..."
    )
    draw.text((12, height + 11), clipped_meta, fill=(226, 232, 240), font=font)

    out_buf = BytesIO()
    canvas.save(out_buf, format="JPEG", quality=quality, optimize=True, subsampling="4:2:0")
    return out_buf.getvalue(), width, out_height


def format_markdown_citation(
    artifact: CaptureArtifact,
    *,
    image_path: Path | None = None,
) -> str:
    """Format a Markdown evidence citation block suitable for T-Notes."""
    status = "Redacted" if artifact.redacted else "Unredacted"
    lines = [
        f"### {artifact.title or artifact.domain or 'Captured Page'}",
        f"- **URL:** {artifact.url}",
        f"- **Workspace:** {artifact.workspace_name}",
        f"- **Captured:** {artifact.captured_at_local} ({artifact.captured_at_utc}) · {status}",
    ]
    if image_path is not None:
        lines.append(f"- **Evidence Image:** `{image_path}`")
    return "\n".join(lines)


class CaptureService:
    """Coordinates redaction injection, frame capture, guaranteed cleanup, and disk saves."""

    def __init__(self, redaction_repo: RedactionRepository, data_dir: Path) -> None:
        self.redaction_repo = redaction_repo
        self.data_dir = Path(data_dir)

    def save_capture(self, artifact: CaptureArtifact) -> Path:
        """Persist a CaptureArtifact JPEG under `<data_dir>/captures/<YYYY-MM-DD>/`."""
        now_local = datetime.now()
        day_dir = captures_root_path(self.data_dir) / now_local.strftime("%Y-%m-%d")
        stamp = now_local.strftime("%H%M%S_%f")[:10]
        slug = _safe_slug(artifact.domain or "page")
        target = day_dir / f"bowser_{stamp}_{slug}.jpg"
        return atomic_write_bytes(target, artifact.jpeg_bytes)

    def capture_viewport_async(
        self,
        viewport: ViewportProtocol,
        *,
        url: str,
        title: str,
        workspace_name: str,
        redacted: bool = True,
        frame_delay_ms: int | None = None,
        on_complete: Callable[[CaptureArtifact], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        """Apply CSS blur redaction, capture after repaint tick, and ALWAYS clear redaction."""
        clear_js = build_clear_redaction_js()
        cleaned = False

        def _ensure_cleared() -> None:
            nonlocal cleaned
            if redacted and not cleaned:
                cleaned = True
                try:
                    viewport.clear_redaction(clear_js, None)
                except Exception:
                    pass

        def _handle_raw_capture(raw_bytes: bytes) -> None:
            try:
                now_local_dt = datetime.now().astimezone()
                now_utc_dt = datetime.now(timezone.utc)
                local_str = now_local_dt.strftime("%Y-%m-%d %H:%M:%S %Z").strip()
                utc_str = now_utc_dt.strftime("%Y-%m-%d %H:%M:%SZ")
                domain = extract_hostname(url) or "local"

                jpeg_bytes, width, height = stamp_and_encode_jpeg(
                    raw_bytes,
                    domain=domain,
                    workspace_name=workspace_name,
                    captured_at_local=local_str,
                    captured_at_utc=utc_str,
                    redacted=redacted,
                    quality=JPEG_QUALITY,
                )
            except Exception as exc:  # noqa: BLE001
                _ensure_cleared()
                if on_error is not None:
                    on_error(str(exc))
                return
            finally:
                _ensure_cleared()

            artifact = CaptureArtifact(
                jpeg_bytes=jpeg_bytes,
                width=width,
                height=height,
                url=url,
                title=title or url,
                domain=domain,
                workspace_name=workspace_name,
                captured_at_local=local_str,
                captured_at_utc=utc_str,
                redacted=redacted,
            )
            on_complete(artifact)

        def _grab_now() -> None:
            try:
                viewport.capture_viewport(_handle_raw_capture)
            except Exception as exc:  # noqa: BLE001
                _ensure_cleared()
                if on_error is not None:
                    on_error(str(exc))

        if not redacted:
            _grab_now()
            return

        delay_ms = (
            frame_delay_ms
            if frame_delay_ms is not None
            else (0 if getattr(viewport, "is_stub_viewport", False) else 60)
        )
        rules = self.redaction_repo.list_rules(enabled_only=True)
        apply_js = build_apply_redaction_js(rules)

        def _after_apply(_count: int) -> None:
            if delay_ms <= 0:
                _grab_now()
            else:
                QTimer.singleShot(delay_ms, _grab_now)

        try:
            viewport.apply_redaction(apply_js, _after_apply)
        except Exception as exc:  # noqa: BLE001
            _ensure_cleared()
            if on_error is not None:
                on_error(str(exc))
