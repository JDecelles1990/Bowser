"""Tests for redaction engine, 85% JPEG capture pipeline, handoff sidecars, and CapturePopover."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QApplication

from src.core.models import CaptureArtifact
from src.core.redaction import (
    build_apply_redaction_js,
    build_clear_redaction_js,
    find_redaction_matches,
    redact_text,
)
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.repositories.redaction_repo import RedactionRepository
from src.services.browser_service import BrowserService
from src.services.capture_service import CaptureService, FOOTER_HEIGHT_PX, stamp_and_encode_jpeg
from src.services.handoff_service import HandoffService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_redaction_rules_and_js_generation(db: DatabaseManager) -> None:
    repo = RedactionRepository(db)
    repo.add_keyword("ContosoSecret")
    rules = repo.list_rules(enabled_only=True)

    sample = (
        "User admin@contoso.com from 10.24.8.15 tenant "
        "123e4567-e89b-12d3-a456-426614174000 token Bearer abcDEF_123.xyz "
        "keyword ContosoSecret"
    )
    matches = find_redaction_matches(sample, rules)
    matched_rules = {m.rule_name for m in matches}
    assert {"email_upn", "ipv4", "guid_tenant", "bearer_jwt"} <= matched_rules
    assert any("ContosoSecret" in m.matched_text for m in matches)

    sanitized = redact_text(sample, rules)
    assert "admin@contoso.com" not in sanitized
    assert "10.24.8.15" not in sanitized
    assert "123e4567-e89b-12d3-a456-426614174000" not in sanitized
    assert "ContosoSecret" not in sanitized

    apply_js = build_apply_redaction_js(rules)
    assert ".bowser-redact-blur" in apply_js
    assert "blur(7px)" in apply_js
    assert '"SCRIPT"' in apply_js and '"STYLE"' in apply_js and '"NOSCRIPT"' in apply_js
    assert "ContosoSecret" in apply_js

    clear_js = build_clear_redaction_js()
    assert "data-bowser-redact-wrapper" in clear_js
    assert "bowser-redact-style" in clear_js


def test_capture_pipeline_stamping_jpeg_and_guaranteed_cleanup(
    qapp,  # noqa: ANN001
    db: DatabaseManager,
    tmp_path: Path,
) -> None:
    redaction_repo = RedactionRepository(db)
    capture_svc = CaptureService(redaction_repo, tmp_path)

    # 1. Verify Pillow 85% JPEG encoding & footer height stamping
    buf = BytesIO()
    Image.new("RGB", (320, 180), (30, 41, 59)).save(buf, format="PNG")
    jpeg_bytes, out_w, out_h = stamp_and_encode_jpeg(
        buf.getvalue(),
        domain="portal.azure.com",
        workspace_name="Work",
        captured_at_local="2026-12-12 23:50:00 EST",
        captured_at_utc="2026-12-13 04:50:00Z",
        redacted=True,
    )
    assert jpeg_bytes[:2] == b"\xff\xd8"  # JPEG SOI marker
    assert out_w == 320
    assert out_h == 180 + FOOTER_HEIGHT_PX
    with Image.open(BytesIO(jpeg_bytes)) as decoded:
        assert decoded.format == "JPEG"
        assert decoded.size == (320, 180 + FOOTER_HEIGHT_PX)

    # 2. Verify guaranteed clear_redaction() even when capture_viewport() fails
    vp = StubViewport("work")
    vp.fail_next_capture = True
    errors: list[str] = []
    results: list[CaptureArtifact] = []
    capture_svc.capture_viewport_async(
        vp,
        url="https://portal.azure.com/tenants",
        title="Azure Portal",
        workspace_name="Work",
        redacted=True,
        frame_delay_ms=0,
        on_complete=results.append,
        on_error=errors.append,
    )
    assert len(errors) == 1
    assert results == []
    assert vp.redaction_apply_count == 1
    assert vp.redaction_clear_count == 1
    assert vp.redaction_active is False

    # 3. Normal capture succeeds and cleans up redaction
    capture_svc.capture_viewport_async(
        vp,
        url="https://portal.azure.com/tenants",
        title="Azure Portal",
        workspace_name="Work",
        redacted=True,
        frame_delay_ms=0,
        on_complete=results.append,
        on_error=errors.append,
    )
    assert len(results) == 1
    assert vp.redaction_apply_count == 2
    assert vp.redaction_clear_count == 2
    assert vp.redaction_active is False

    saved = capture_svc.save_capture(results[0])
    assert saved.exists()
    assert saved.parent.parent == tmp_path / "captures"

    # 4. HandoffService writes atomic .jpg + .json sidecar strictly in tmp_path/handoff
    handoff_svc = HandoffService(tmp_path)
    handoff_res = handoff_svc.handoff_capture(
        results[0],
        summary="Tenant outage triage",
        copy_image=True,
    )
    assert handoff_res.jpg_path.exists()
    assert handoff_res.json_path.exists()
    assert handoff_res.jpg_path.parent == tmp_path / "handoff"
    assert handoff_res.copied_to_clipboard is True

    sidecar = json.loads(handoff_res.json_path.read_text(encoding="utf-8"))
    assert sidecar["url"] == "https://portal.azure.com/tenants"
    assert sidecar["workspace"] == "Work"
    assert sidecar["redacted"] is True
    assert sidecar["summary"] == "Tenant outage triage"
    assert sidecar["image_file"] == handoff_res.jpg_path.name


def test_main_window_capture_popover_shortcut_and_actions(
    qapp,  # noqa: ANN001
    db: DatabaseManager,
    tmp_path: Path,
) -> None:
    service = BrowserService(BrowserRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        win._on_spotlight_submitted("https://status.example.com/incident/99")
        win.handle_action("capture_sanitized_evidence")

        assert win.capture_popover.parent() is win
        assert win.capture_popover.isVisible() is True
        assert win.capture_popover.artifact is not None
        assert win.capture_popover.artifact.redacted is True
        assert "[REDACTED]" in win.capture_popover.meta_label.text()

        # Save to tmp_path/captures/<YYYY-MM-DD>/
        win.capture_popover.save_btn.click()
        saved_files = list((tmp_path / "captures").rglob("*.jpg"))
        assert len(saved_files) == 1

        # Copy Markdown + Handoff bundle
        win.capture_popover.copy_md_btn.click()
        assert "https://status.example.com/incident/99" in QApplication.clipboard().text()
        assert len(list((tmp_path / "handoff").glob("*.json"))) == 1

        # Toggle Redaction Off -> re-captures unredacted
        win.capture_popover.redact_btn.click()
        assert win.capture_popover.artifact is not None
        assert win.capture_popover.artifact.redacted is False
        assert "[UNREDACTED]" in win.capture_popover.meta_label.text()
    finally:
        win.close()
