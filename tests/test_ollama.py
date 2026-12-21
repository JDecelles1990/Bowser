"""Tests for native Ollama client, micro-skills, QThread cancellation, and AIPopover."""

from __future__ import annotations

import base64
import json
import time

import httpx
import pytest
from PySide6.QtWidgets import QApplication

from src.core.ollama_actions import (
    OLLAMA_CHAT_MODEL,
    OLLAMA_CHAT_NUM_CTX,
    OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_NUM_CTX,
    OLLAMA_EMBED_NUM_GPU,
    VisionTriageResult,
    build_chat_messages,
    get_action_spec,
    list_action_specs,
    parse_vision_triage_json,
    select_context_menu_actions,
)
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.services.ollama_client import OllamaClient, OllamaUnavailableError
from src.services.ollama_worker import OllamaWorkerManager
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_ollama_actions_static_system_prompts_and_contracts() -> None:
    specs = list_action_specs()
    assert [s.action_id for s in specs] == [
        "summarize_page",
        "explain_error",
        "translate_en_fr",
        "extract_markdown_table",
        "vision_triage",
        "explain_selection",
        "translate_fr_to_en",
        "translate_en_to_fr",
        "explain_and_translate",
    ]

    # System prompt must be 100% static across varying dynamic inputs (KV cache reuse)
    for spec in specs:
        m1 = build_chat_messages(spec, "input one", page_title="Page A", page_url="https://a.test")
        m2 = build_chat_messages(spec, "input two", page_title="Page B", page_url="https://b.test")
        assert m1[0]["role"] == "system"
        assert m1[0]["content"] == spec.system_prompt
        assert m1[0] == m2[0]
        assert m1[1]["role"] == "user"
        assert "input one" in m1[1]["content"]

    explain_spec = get_action_spec("explain_error")
    assert "missing" in explain_spec.system_prompt.lower()
    assert "guessing" in explain_spec.system_prompt.lower()

    vision_spec = get_action_spec("vision_triage")
    assert vision_spec.temperature == 0.0
    for required_key in ("error_code", "summary", "probable_cause", "checks"):
        assert required_key in vision_spec.system_prompt

    # Context-menu selection routing
    assert select_context_menu_actions("") == ("summarize_page", "vision_triage")
    assert select_context_menu_actions("NullReferenceException") == (
        "explain_selection",
        "translate_fr_to_en",
        "translate_en_to_fr",
        "explain_and_translate",
        "explain_error",
        "extract_markdown_table",
    )


def test_vision_triage_strips_markdown_fences_before_pydantic() -> None:
    fenced = (
        "```json\n"
        '{"error_code": "HTTP_502", "summary": "Bad Gateway", '
        '"probable_cause": "Upstream timeout", "checks": ["Check nginx logs", "Verify pod health"]}\n'
        "```"
    )
    parsed = parse_vision_triage_json(fenced)
    assert isinstance(parsed, VisionTriageResult)
    assert parsed.error_code == "HTTP_502"
    assert len(parsed.checks) == 2


def test_ollama_client_native_endpoints_and_payloads() -> None:
    captured_requests: list[tuple[str, dict]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert not request.url.path.startswith("/v1")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:4b"}]})
        if request.url.path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            captured_requests.append((request.url.path, payload))
            if payload.get("format"):
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "content": '```json\n{"error_code":"ERR_CONN","summary":"DB down","probable_cause":"Port closed","checks":["Check pg"]}\n```'
                        }
                    },
                )
            return httpx.Response(200, json={"message": {"content": "- Bullet 1\n- Bullet 2"}})
        if request.url.path == "/api/embed":
            payload = json.loads(request.content.decode("utf-8"))
            captured_requests.append((request.url.path, payload))
            return httpx.Response(200, json={"embeddings": [[3.0, 4.0]]})
        return httpx.Response(404)

    client = OllamaClient(transport=httpx.MockTransport(_handler))
    health = client.check_health()
    assert health.online is True
    assert health.models == ("qwen3.5:4b",)

    # Chat micro-skill
    sum_res = client.run_action(get_action_spec("summarize_page"), "Hello world")
    assert "- Bullet 1" in sum_res.display_text
    chat_path, chat_payload = captured_requests[-1]
    assert chat_path == "/api/chat"
    assert chat_payload["model"] == OLLAMA_CHAT_MODEL
    assert chat_payload["think"] is False
    assert chat_payload["stream"] is False
    assert chat_payload["options"] == {"num_ctx": OLLAMA_CHAT_NUM_CTX, "temperature": 0.1}

    # Vision triage with JPEG bytes + JSON schema format + fence stripping
    fake_jpeg = b"\xff\xd8\xff\xe0TEST"
    vis_res = client.run_action(
        get_action_spec("vision_triage"),
        "502 page",
        image_bytes=fake_jpeg,
    )
    assert vis_res.structured is not None
    assert vis_res.structured.error_code == "ERR_CONN"
    vis_path, vis_payload = captured_requests[-1]
    assert vis_path == "/api/chat"
    assert vis_payload["options"] == {"num_ctx": OLLAMA_CHAT_NUM_CTX, "temperature": 0.0}
    assert vis_payload["format"] == VisionTriageResult.model_json_schema()
    assert vis_payload["messages"][1]["images"] == [base64.b64encode(fake_jpeg).decode("ascii")]

    # CPU-only embedding
    vec = client.embed("hello")
    assert pytest.approx(vec, rel=1e-5) == [0.6, 0.8]
    emb_path, emb_payload = captured_requests[-1]
    assert emb_path == "/api/embed"
    assert emb_payload["model"] == OLLAMA_EMBED_MODEL
    assert emb_payload["options"] == {
        "num_gpu": OLLAMA_EMBED_NUM_GPU,
        "num_ctx": OLLAMA_EMBED_NUM_CTX,
    }


def test_ollama_client_connection_refused_graceful_degradation() -> None:
    def _refused(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    client = OllamaClient(transport=httpx.MockTransport(_refused))
    health = client.check_health(timeout=0.5)
    assert health.online is False
    assert health.models == ()

    with pytest.raises(OllamaUnavailableError):
        client.run_action(get_action_spec("summarize_page"), "Hello")

    with pytest.raises(OllamaUnavailableError):
        client.embed("Hello")


def test_worker_manager_monotonic_cancellation_and_clean_shutdown(qapp) -> None:  # noqa: ANN001
    def _slow_then_fast(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        user_content = payload["messages"][1]["content"]
        if "SLOW" in user_content:
            time.sleep(0.18)
            return httpx.Response(200, json={"message": {"content": "STALE_RESPONSE"}})
        return httpx.Response(200, json={"message": {"content": "FRESH_RESPONSE"}})

    client = OllamaClient(transport=httpx.MockTransport(_slow_then_fast))
    manager = OllamaWorkerManager(client)
    completed: list[tuple[int, str]] = []
    manager.action_completed.connect(lambda rid, res: completed.append((rid, res.display_text)))

    spec = get_action_spec("summarize_page")
    req1 = manager.submit_action(spec, "SLOW request")
    req2 = manager.submit_action(spec, "FAST request")
    assert req2 > req1

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and (not completed or manager.active_thread_count > 0):
        qapp.processEvents()
        time.sleep(0.01)

    manager.shutdown(2000)
    assert completed == [(req2, "FRESH_RESPONSE")]


def test_main_window_ai_popover_shortcut_copy_and_rerun(qapp, db: DatabaseManager) -> None:  # noqa: ANN001
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:4b"}]})
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": "- Summary line 1"}})
        return httpx.Response(404)

    service = BrowserService(BrowserRepository(db))
    client = OllamaClient(transport=httpx.MockTransport(_handler))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        ollama_client=client,
        auto_probe_ollama=False,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        vp = win.active_viewport()
        assert isinstance(vp, StubViewport)
        vp.set_stub_page_text("Sample architectural guide for local browser AI.")

        win.handle_action("toggle_ai_popover")
        assert win.ai_popover.parent() is win
        assert win.ai_popover.isVisible() is True

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and win.ai_popover.output_view.toPlainText() != "- Summary line 1":
            qapp.processEvents()
            time.sleep(0.01)

        assert win.ai_popover.output_view.toPlainText() == "- Summary line 1"
        assert win.ai_popover.status_badge.property("online") is True

        # Copy button puts result in clipboard
        win.ai_popover.copy_btn.click()
        assert QApplication.clipboard().text() == "- Summary line 1"

        # Close button hides popover
        win.ai_popover.close_btn.click()
        assert win.ai_popover.isVisible() is False
    finally:
        win.close()


@pytest.mark.live_ollama
def test_live_ollama_smoke() -> None:
    """Optional live smoke test against http://127.0.0.1:11434 (skipped by default)."""
    client = OllamaClient()
    health = client.check_health(timeout=2.0)
    if not health.online:
        pytest.skip("Local Ollama daemon is not running on 127.0.0.1:11434")
    res = client.run_action(
        get_action_spec("summarize_page"),
        "Bowser is a PySide6 desktop browser with SQLite WAL and local Ollama micro-skills.",
    )
    assert res.display_text.strip()
