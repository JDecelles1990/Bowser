"""Tests for Unified Command Palette fuzzy filtering, prefix routing, and keyboard navigation."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from src.core.command_palette import (
    PaletteItem,
    filter_palette_items,
    fuzzy_score,
    parse_palette_query,
)
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.browser_service import BrowserService
from src.services.web_memory_service import WebMemoryService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_command_palette_prefix_parsing_and_fuzzy_scoring() -> None:
    assert parse_palette_query("@Lab") == ("workspace_tab", "Lab")
    assert parse_palette_query("★GitHub") == ("favorite_side_app", "GitHub")
    assert parse_palette_query("*Notes") == ("favorite_side_app", "Notes")
    assert parse_palette_query(">Shield") == ("command", "Shield")
    assert parse_palette_query("#kubernetes") == ("web_memory", "kubernetes")
    assert parse_palette_query("?summarize") == ("ai_skill", "summarize")
    assert parse_palette_query("plain query") == (None, "plain query")

    assert fuzzy_score("shield", "Toggle Read-Only Shield") > 0.0
    assert fuzzy_score("trs", "Toggle Read-Only Shield") > 0.0
    assert fuzzy_score("zzz", "Toggle Read-Only Shield") == 0.0

    items = [
        PaletteItem("1", "workspace_tab", "@", "🧭", "Switch to Lab", "Workspace"),
        PaletteItem("2", "favorite_side_app", "★", "🐙", "GitHub", "Global Favorite"),
        PaletteItem("3", "command", ">", "🛡️", "Toggle Read-Only Shield", "Ctrl+Alt+R"),
        PaletteItem("4", "web_memory", "#", "🧠", "Kubernetes Runbook", "runbooks.example.com"),
        PaletteItem("5", "ai_skill", "?", "📝", "Summarize Page", "Ollama AI"),
    ]
    assert [i.item_id for i in filter_palette_items("@", items)] == ["1"]
    assert [i.item_id for i in filter_palette_items("★", items)] == ["2"]
    assert [i.item_id for i in filter_palette_items("*", items)] == ["2"]
    assert [i.item_id for i in filter_palette_items(">shield", items)] == ["3"]
    assert [i.item_id for i in filter_palette_items("#kube", items)] == ["4"]
    assert [i.item_id for i in filter_palette_items("?sum", items)] == ["5"]


def test_main_window_command_palette_keyboard_navigation(
    qapp,  # noqa: ANN001
    db: DatabaseManager,
    tmp_path: Path,
) -> None:
    service = BrowserService(BrowserRepository(db))
    mem_svc = WebMemoryService(WebMemoryRepository(db))
    ws = service.list_workspaces("persistent")[0]
    mem_svc.capture_page(
        url="https://docs.pydantic.dev/latest/",
        title="Pydantic v2 Docs",
        raw_text="Model validation with Pydantic BaseModel.",
        workspace_id=ws.id,
        is_ephemeral=False,
    )

    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        web_memory_service=mem_svc,
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        win.handle_action("toggle_command_palette")
        assert win.command_palette.parent() is win
        assert win.command_palette.isVisible() is True

        # Prefix '>' lists Bowser commands including Capture Sanitized Evidence, Read Aloud, Detach & Bubble
        win.command_palette.search_input.setText(">")
        assert len(win.command_palette.filtered_items) == 19
        cmd_ids = {it.item_id for it in win.command_palette.filtered_items}
        assert {"cmd:read_aloud_tts", "cmd:detach_tab", "cmd:toggle_bubble"}.issubset(cmd_ids)

        # Arrow Down moves selection, Arrow Up returns, Esc closes
        QTest.keyClick(win.command_palette.search_input, Qt.Key.Key_Down)
        assert win.command_palette.selected_index == 1
        QTest.keyClick(win.command_palette.search_input, Qt.Key.Key_Up)
        assert win.command_palette.selected_index == 0

        # Filter to '@Lab' and press Enter -> switches to Lab workspace
        win.command_palette.search_input.setText("@Switch to Lab")
        assert win.command_palette.filtered_items[0].title == "Switch to Lab"
        QTest.keyClick(win.command_palette.search_input, Qt.Key.Key_Return)
        assert win.command_palette.isVisible() is False
        assert win.active_workspace().name == "Lab"

        # Re-open and filter '#Pydantic' -> opens web memory URL
        win.handle_action("toggle_command_palette")
        win.command_palette.search_input.setText("#Pydantic")
        assert len(win.command_palette.filtered_items) == 1
        QTest.keyClick(win.command_palette.search_input, Qt.Key.Key_Return)
        assert win.active_viewport().current_url() == "https://docs.pydantic.dev/latest/"

        # Re-open and press Esc -> closes cleanly
        win.handle_action("toggle_command_palette")
        assert win.command_palette.isVisible() is True
        QTest.keyClick(win.command_palette.search_input, Qt.Key.Key_Escape)
        assert win.command_palette.isVisible() is False
    finally:
        win.close()
