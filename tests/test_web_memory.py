"""Tests for SQLite FTS5 triggers, SHA-256 deduplication, hybrid RRF search, and drawer UI."""

from __future__ import annotations

import json

import httpx
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.repositories.web_memory_repo import WebMemoryRepository, sanitize_fts5_query
from src.services.browser_service import BrowserService
from src.services.ollama_client import OllamaClient
from src.services.web_memory_service import MAX_CONTENT_CHARS, WebMemoryService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_fts5_triggers_sha256_dedup_and_exclusions(db: DatabaseManager) -> None:
    repo = WebMemoryRepository(db)
    svc = WebMemoryService(repo)
    work_ws = BrowserRepository(db).list_workspaces("persistent")[0]

    # Ephemeral workspaces are never indexed
    ephem_res = svc.capture_page(
        url="https://docs.python.org/3/",
        title="Python Docs",
        raw_text="Python documentation for asyncio and sqlite3.",
        workspace_id=work_ws.id,
        is_ephemeral=True,
    )
    assert ephem_res.status == "skipped_ephemeral"

    # Non-http(s) URLs are skipped cleanly
    for bad_url in ("about:blank", "chrome://settings", "data:text/plain,hello", "file:///C:/a.txt"):
        res = svc.capture_page(
            url=bad_url,
            title="Local",
            raw_text="Some content longer than ten characters.",
            workspace_id=work_ws.id,
            is_ephemeral=False,
        )
        assert res.status == "skipped_scheme"

    # Pre-seeded excluded auth/login/vault/localhost domains are skipped
    for auth_url in (
        "https://login.microsoftonline.com/common/oauth2",
        "https://vault.internal.corp/secrets",
        "https://sso.okta.com/app",
        "http://localhost:8080/admin",
    ):
        res = svc.capture_page(
            url=auth_url,
            title="Auth Page",
            raw_text="Enter your password and MFA token here.",
            workspace_id=work_ws.id,
            is_ephemeral=False,
        )
        assert res.status == "skipped_excluded"

    # Normal capture saves and caps text at 30,000 chars
    long_text = "kubernetes pod crashloopbackoff " + ("x" * 35_000)
    saved = svc.capture_page(
        url="https://runbooks.example.com/k8s",
        title="Kubernetes Runbook",
        raw_text=long_text,
        workspace_id=work_ws.id,
        is_ephemeral=False,
    )
    assert saved.status == "saved"
    assert saved.needs_embedding is True
    assert saved.entry is not None
    assert len(saved.entry.content_text) == MAX_CONTENT_CHARS

    # Identical content -> SHA-256 unchanged short-circuit (no DB write, no re-embed)
    unchanged = svc.capture_page(
        url="https://runbooks.example.com/k8s",
        title="Kubernetes Runbook",
        raw_text=long_text,
        workspace_id=work_ws.id,
        is_ephemeral=False,
    )
    assert unchanged.status == "unchanged"
    assert unchanged.needs_embedding is False

    # FTS5 insert trigger synced
    hits = svc.search_fts_only("crashloopbackoff")
    assert len(hits) == 1
    assert hits[0].url == "https://runbooks.example.com/k8s"

    # FTS5 update trigger synced & old token removed
    svc.store_embedding(saved.entry.id, saved.entry.content_sha256, [1.0, 0.0, 0.0])
    updated = svc.capture_page(
        url="https://runbooks.example.com/k8s",
        title="Kubernetes Runbook v2",
        raw_text="Updated guide covering imagepullbackoff troubleshooting steps.",
        workspace_id=work_ws.id,
        is_ephemeral=False,
    )
    assert updated.status == "saved"
    assert updated.needs_embedding is True
    assert updated.entry is not None and updated.entry.has_embedding is False
    assert svc.search_fts_only("crashloopbackoff") == []
    assert len(svc.search_fts_only("imagepullbackoff")) == 1

    # Blank queries list recent captures; punctuation-only queries return [] cleanly without SQLite errors
    assert len(svc.search_fts_only("")) == 1
    assert len(svc.search_fts_only("   ")) == 1
    assert sanitize_fts5_query("??? --- ::: !!!") == ""
    for weird in ("???", "---", "::: !!!", "()", "AND OR NOT ()"):
        assert svc.search_fts_only(weird) == []

    # FTS5 delete trigger synced
    assert repo.delete_entry(updated.entry.id) is True
    assert svc.search_fts_only("imagepullbackoff") == []


def test_hybrid_rrf_search_and_offline_fts5_fallback(db: DatabaseManager) -> None:
    repo = WebMemoryRepository(db)
    ws = BrowserRepository(db).list_workspaces("persistent")[0]

    def _embed_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "qwen3-embedding:0.6b"
        assert body["options"] == {"num_gpu": 0, "num_ctx": 2048}
        return httpx.Response(200, json={"embeddings": [[0.0, 1.0, 0.0]]})

    online_client = OllamaClient(transport=httpx.MockTransport(_embed_handler))
    svc = WebMemoryService(repo, ollama_client=online_client)

    r1 = svc.capture_page(
        url="https://docs.example.com/alpha",
        title="Alpha Latency Notes",
        raw_text="Exact keyword latency spike in gateway worker pool.",
        workspace_id=ws.id,
        is_ephemeral=False,
    )
    r2 = svc.capture_page(
        url="https://docs.example.com/beta",
        title="Beta Semantic Guide",
        raw_text="Slow p99 response diagnosis for upstream proxies.",
        workspace_id=ws.id,
        is_ephemeral=False,
    )
    assert r1.entry is not None and r2.entry is not None

    # Embed r2 strongly aligned with query vector [0, 1, 0], r1 orthogonal
    svc.store_embedding(r1.entry.id, r1.entry.content_sha256, [1.0, 0.0, 0.0])
    svc.store_embedding(r2.entry.id, r2.entry.content_sha256, [0.0, 1.0, 0.0])

    hits, mode = svc.search("latency")
    assert mode == "hybrid"
    urls = [h.url for h in hits]
    # Both BM25 match (alpha) and semantic match (beta) appear in fused RRF results
    assert "https://docs.example.com/alpha" in urls
    assert "https://docs.example.com/beta" in urls

    # When Ollama is unreachable, search degrades seamlessly to pure FTS5 BM25
    def _offline_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    offline_svc = WebMemoryService(
        repo,
        ollama_client=OllamaClient(transport=httpx.MockTransport(_offline_handler)),
    )
    fallback_hits, fallback_mode = offline_svc.search("latency")
    assert fallback_mode == "fts5"
    assert [h.url for h in fallback_hits] == ["https://docs.example.com/alpha"]


def test_web_memory_drawer_and_overview_secondary_section(qapp, db: DatabaseManager) -> None:  # noqa: ANN001
    service = BrowserService(BrowserRepository(db))
    repo = WebMemoryRepository(db)
    mem_svc = WebMemoryService(repo)
    ws = service.list_workspaces("persistent")[0]
    mem_svc.capture_page(
        url="https://fastapi.tiangolo.com/tutorial/",
        title="FastAPI Tutorial",
        raw_text="Build APIs quickly with FastAPI and Pydantic validation.",
        workspace_id=ws.id,
        is_ephemeral=False,
    )

    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        web_memory_service=mem_svc,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        # Ctrl+Alt+M opens Web Memory Drawer as direct child of MainWindow
        win.handle_action("toggle_web_memory")
        assert win.web_memory_drawer.parent() is win
        assert win.web_memory_drawer.isVisible() is True

        win.web_memory_drawer.search_input.setText("FastAPI")
        assert len(win.web_memory_drawer.hits) == 1
        assert win.web_memory_drawer.hits[0].url == "https://fastapi.tiangolo.com/tutorial/"

        # Pressing Enter opens result in active workspace and hides drawer
        QTest.keyClick(win.web_memory_drawer.search_input, Qt.Key.Key_Return)
        assert win.web_memory_drawer.isVisible() is False
        assert win.active_viewport().current_url() == "https://fastapi.tiangolo.com/tutorial/"

        # Overview Page filter shows secondary Web Memory Matches section
        win.set_overview_visible(True)
        win.overview_page.filter_input.setText("Pydantic")
        assert win.overview_page._memory_section.isVisible() is True
        assert "Web Memory Matches (1)" in win.overview_page._memory_header.text()
    finally:
        win.close()
