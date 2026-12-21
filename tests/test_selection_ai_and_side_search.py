"""Offscreen tests for Pass 10: Selection Ollama Actions, Quick-Pill, and Side Panel Google Search."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.core.ollama_actions import (
    OLLAMA_CHAT_MODEL,
    OLLAMA_CHAT_NUM_CTX,
    SELECTION_ACTION_ORDER,
    build_chat_messages,
    get_action_spec,
    list_selection_action_specs,
    normalize_selection_text,
)
from src.core.shortcuts import ShortcutRegistry
from src.core.uri_router import build_google_search_url
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.services.ollama_client import OllamaClient
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_window(
    db: DatabaseManager,
    tmp_path: Path,
    ollama_client: OllamaClient | None = None,
) -> MainWindow:
    service = BrowserService(BrowserRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        ollama_client=ollama_client,
        data_dir=tmp_path,
        auto_probe_ollama=False,
        capture_debounce_ms=60_000,
    )
    win.resize(1280, 800)
    win.move(100, 100)
    win.show()
    return win


def _wait_until(qapp, predicate, timeout_s: float = 2.0) -> bool:  # noqa: ANN001
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def test_selection_action_specs_normalization_and_native_payloads() -> None:
    assert normalize_selection_text("  bonjour\u2029monde\r\ntest\r!  ") == "bonjour\nmonde\ntest\n!"
    assert len(normalize_selection_text("a" * 9000, max_chars=8000)) == 8000

    sel_specs = list_selection_action_specs()
    assert tuple(s.action_id for s in sel_specs) == SELECTION_ACTION_ORDER
    assert SELECTION_ACTION_ORDER == (
        "explain_selection",
        "translate_fr_to_en",
        "translate_en_to_fr",
        "explain_and_translate",
    )

    # Static system prompt & \u2029 normalization
    for spec in sel_specs:
        assert spec.temperature == 0.1
        m1 = build_chat_messages(spec, "line1\u2029line2", page_url="https://example.com")
        m2 = build_chat_messages(spec, "other text", page_url="https://other.org")
        assert m1[0]["role"] == "system"
        assert m1[0]["content"] == spec.system_prompt
        assert m1[0] == m2[0]
        assert "\u2029" not in m1[1]["content"]
        assert "line1\nline2" in m1[1]["content"]

    assert "missing" in get_action_spec("explain_selection").system_prompt.lower()
    assert "guessing" in get_action_spec("explain_selection").system_prompt.lower()
    assert "ONLY the translated text" in get_action_spec("translate_fr_to_en").system_prompt
    assert "ONLY the translated text" in get_action_spec("translate_en_to_fr").system_prompt
    assert "Canadian French" in get_action_spec("translate_en_to_fr").system_prompt
    assert "Explanation:" in get_action_spec("explain_and_translate").system_prompt
    assert "Translation" in get_action_spec("explain_and_translate").system_prompt

    # Verify native /api/chat payloads across all 4 new selection actions
    recorded: list[tuple[str, dict]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert not request.url.path.startswith("/v1")
        assert request.url.path == "/api/chat"
        payload = json.loads(request.content.decode("utf-8"))
        recorded.append((request.url.path, payload))
        return httpx.Response(200, json={"message": {"content": "OK"}})

    client = OllamaClient(transport=httpx.MockTransport(_handler))
    for spec in sel_specs:
        res = client.run_action(spec, "Bonjour\u2029le monde")
        assert res.display_text == "OK"

    assert len(recorded) == 4
    for path, body in recorded:
        assert path == "/api/chat"
        assert body["model"] == OLLAMA_CHAT_MODEL
        assert body["think"] is False
        assert body["stream"] is False
        assert body["options"]["num_ctx"] == OLLAMA_CHAT_NUM_CTX
        assert body["options"]["temperature"] == 0.1
        assert "\u2029" not in body["messages"][1]["content"]


def test_build_google_search_url_encoding_and_validation() -> None:
    url = build_google_search_url("  café   français & cœur\u2029test  ")
    assert url.startswith("https://www.google.com/search?q=")
    assert "caf%C3%A9" in url
    assert "fran%C3%A7ais" in url
    assert "%26" in url
    assert "c%C5%93ur" in url
    assert "+" in url

    long_url = build_google_search_url("x" * 700, max_chars=500)
    assert long_url == "https://www.google.com/search?q=" + ("x" * 500)

    for bad in ("", "   ", "\n\t\u2029"):
        with pytest.raises(ValueError, match="empty"):
            build_google_search_url(bad)


def test_selection_quick_pill_lifecycle_setting_focus_and_clamping(
    qapp, db: DatabaseManager, tmp_path: Path  # noqa: ANN001
) -> None:
    win = _make_window(db, tmp_path)
    try:
        pill = win.selection_quick_pill
        assert pill.parent() is win
        assert pill.focusPolicy() == Qt.FocusPolicy.NoFocus
        for btn in (pill.explain_btn, pill.translate_btn, pill.both_btn, pill.search_btn):
            assert btn.focusPolicy() == Qt.FocusPolicy.NoFocus

        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)

        # Release selection near bottom-right corner -> clamped strictly inside MainWindow
        br = win.mapToGlobal(win.rect().bottomRight())
        vp.trigger_stub_selection_pill("Zero-copy compositing", (br.x() + 50, br.y() + 50))
        qapp.processEvents()
        assert pill.isVisible() is True
        assert pill.geometry().left() >= 0
        assert pill.geometry().top() >= 0
        assert pill.geometry().right() <= win.width()
        assert pill.geometry().bottom() <= win.height()

        # Esc dismisses SelectionQuickPill
        win.handle_action("dismiss_overlay")
        qapp.processEvents()
        assert pill.isVisible() is False

        # Re-open and click outside -> dismisses cleanly
        vp.trigger_stub_selection_pill("Déploiement continu", (br.x() - 300, br.y() - 300))
        qapp.processEvents()
        assert pill.isVisible() is True
        win.handle_global_mouse_press(win.x() + 20, win.y() + 20)
        assert pill.isVisible() is False

        # SettingsPage toggle disables auto-pill
        win.set_settings_visible(True)
        qapp.processEvents()
        assert win.settings_page.selection_pill_cb.isChecked() is True
        win.settings_page.selection_pill_cb.setChecked(False)
        qapp.processEvents()
        assert win.settings_service.get_selection_quick_pill_enabled() is False

        win.set_settings_visible(False)
        qapp.processEvents()
        vp.trigger_stub_selection_pill("Should stay hidden", (400, 300))
        qapp.processEvents()
        assert pill.isVisible() is False
    finally:
        win.close()


def test_ai_popover_selection_mode_cache_rerun_cancel_copy_and_offline(
    qapp, db: DatabaseManager, tmp_path: Path  # noqa: ANN001
) -> None:
    call_counts: dict[str, int] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:4b"}]})
        payload = json.loads(request.content.decode("utf-8"))
        sys_prompt = payload["messages"][0]["content"]
        if "French-to-English" in sys_prompt:
            key = "fr_en"
            time.sleep(0.05)
            out = "Continuous deployment"
        elif "English-to-Canadian-French" in sys_prompt:
            key = "en_fr"
            out = "Déploiement continu"
        elif "two compact plain-text sections" in sys_prompt:
            key = "both"
            out = "Explanation: Automated release pipeline.\nTranslation (FR ⇄ EN): Déploiement continu"
        else:
            key = "explain"
            out = "Explained concept."
        call_counts[key] = call_counts.get(key, 0) + 1
        return httpx.Response(200, json={"message": {"content": out}})

    client = OllamaClient(transport=httpx.MockTransport(_handler))
    win = _make_window(db, tmp_path, ollama_client=client)
    try:
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)

        # Trigger selection context action near right edge -> anchored & clamped inside window
        far_right = win.mapToGlobal(win.rect().topRight())
        vp.trigger_stub_context_ai_action(
            "explain_selection",
            "Continuous\u2029deployment",
            (far_right.x() - 10, far_right.y() + 40),
        )
        assert _wait_until(
            qapp, lambda: win.ai_popover.output_view.toPlainText() == "Explained concept."
        )
        assert win.ai_popover.mode == "selection"
        assert win.ai_popover.search_btn.isVisible() is True
        assert win.ai_popover.selection_quote_lbl.isVisible() is True
        assert win.ai_popover.geometry().right() <= win.width()
        assert call_counts["explain"] == 1

        # Switch to EN -> FR
        en_fr_chip = win.ai_popover.selection_chip("translate_en_to_fr")
        assert en_fr_chip is not None
        en_fr_chip.click()
        assert _wait_until(
            qapp, lambda: win.ai_popover.output_view.toPlainText() == "Déploiement continu"
        )
        assert call_counts["en_fr"] == 1

        # Switch back to Explain -> served from cache (no second HTTP call!)
        explain_chip = win.ai_popover.selection_chip("explain_selection")
        assert explain_chip is not None
        explain_chip.click()
        qapp.processEvents()
        assert win.ai_popover.output_view.toPlainText() == "Explained concept."
        assert call_counts["explain"] == 1

        # 🔄 Re-run bypasses cache and increments HTTP call count
        win.ai_popover.rerun_btn.click()
        assert _wait_until(
            qapp,
            lambda: (
                call_counts.get("explain", 0) == 2
                and win.ai_popover.output_view.toPlainText() == "Explained concept."
            ),
        )

        # Copy button copies result to clipboard
        win.ai_popover.copy_btn.click()
        assert QApplication.clipboard().text() == "Explained concept."

        # Stale-request cancellation: FR -> EN (slow) superseded by Both (fast)
        fr_en_chip = win.ai_popover.selection_chip("translate_fr_to_en")
        both_chip = win.ai_popover.selection_chip("explain_and_translate")
        assert fr_en_chip is not None and both_chip is not None
        fr_en_chip.click()
        both_chip.click()
        assert _wait_until(qapp, lambda: "Automated release pipeline" in win.ai_popover.output_view.toPlainText())
        # Wait past FR -> EN sleep to ensure stale result never overwrites Both
        time.sleep(0.1)
        qapp.processEvents()
        assert "Automated release pipeline" in win.ai_popover.output_view.toPlainText()

        # Close clears cache and anchor
        win.ai_popover.close_btn.click()
        assert win.ai_popover.isVisible() is False
        assert win.ai_popover.anchor_global_pos is None
    finally:
        win.close()

    # Offline graceful degradation
    def _refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_win = _make_window(
        db,
        tmp_path,
        ollama_client=OllamaClient(transport=httpx.MockTransport(_refused)),
    )
    try:
        offline_win.on_ai_context_action("explain_selection", "TCP handshake", None)
        assert _wait_until(
            qapp, lambda: "offline" in offline_win.ai_popover.output_view.toPlainText().lower()
        )
        assert offline_win.ai_popover.status_badge.property("online") is False
    finally:
        offline_win.close()


def test_ctrl_alt_i_selection_aware_and_google_search_in_side_panel(
    qapp, db: DatabaseManager, tmp_path: Path  # noqa: ANN001
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "Stub reply"}})

    client = OllamaClient(transport=httpx.MockTransport(_handler))
    win = _make_window(db, tmp_path, ollama_client=client)
    try:
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)

        # Ctrl+Alt+I with empty selection -> Page Mode
        vp.set_stub_selection_text("")
        win.handle_action("toggle_ai_popover")
        qapp.processEvents()
        assert win.ai_popover.isVisible() is True
        assert win.ai_popover.mode == "page"
        win.ai_popover.close_btn.click()

        # Ctrl+Alt+I with highlighted text -> Selection Mode
        vp.set_stub_selection_text("PySide6 QWebEngineProfile")
        win.handle_action("toggle_ai_popover")
        qapp.processEvents()
        assert win.ai_popover.isVisible() is True
        assert win.ai_popover.mode == "selection"
        assert win.ai_popover.selection_snapshot == "PySide6 QWebEngineProfile"

        # Ctrl+Alt+G opens Google Search in Right Side Panel (mobile default, rail visible, no pinned highlight)
        apps = win.service.list_side_apps()
        assert apps
        win.open_side_app(apps[0].id)
        qapp.processEvents()
        assert win.right_popover.button_for(apps[0].id).property("active") is True

        win.handle_action("search_selection_google_side_panel")
        qapp.processEvents()
        assert win.side_pane.isVisible() is True
        assert win.right_popover.isVisible() is True
        assert win.side_pane.active_app is None
        assert win.right_popover.button_for(apps[0].id).property("active") is False
        assert win.side_pane.viewport is not None
        assert win.side_pane.viewport.profile_key() == "side_app_mobile"
        assert (
            win.side_pane.viewport.current_url()
            == "https://www.google.com/search?q=PySide6+QWebEngineProfile"
        )

        # Mobile/Desktop toggle reloads ad-hoc search in desktop profile
        win.side_pane.mode_btn.click()
        qapp.processEvents()
        assert win.side_pane.viewport.profile_key() == "side_app_desktop"
        assert (
            win.side_pane.viewport.current_url()
            == "https://www.google.com/search?q=PySide6+QWebEngineProfile"
        )

        # Context menu & Quick-Pill 🔍 routes work in Floating mode too
        win.side_pane.dock_btn.click()
        qapp.processEvents()
        assert win.side_pane.is_floating is True
        vp.trigger_stub_google_side_search("café latte")
        qapp.processEvents()
        assert win.side_pane.viewport.current_url() == "https://www.google.com/search?q=caf%C3%A9+latte"
        assert win.right_popover.isVisible() is True
        assert win.side_pane.geometry().right() < win.right_popover.geometry().left()

        # Clicking pinned rail icon switches smoothly back to that Side-App
        win.right_popover.button_for(apps[0].id).click()
        qapp.processEvents()
        assert win.side_pane.active_app is not None
        assert win.side_pane.active_app.id == apps[0].id
        assert win.right_popover.button_for(apps[0].id).property("active") is True
    finally:
        win.close()
