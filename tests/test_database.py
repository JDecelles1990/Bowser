"""Tests for SQLite WAL pragmas, migrations, seeding, CRUD, and transactions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.paths import resolve_data_dir
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService


def test_resolve_data_dir_override(tmp_path: Path) -> None:
    resolved = resolve_data_dir(tmp_path / "custom_data")
    assert resolved == (tmp_path / "custom_data").resolve()


def test_pragmas_and_idempotent_migrations(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "test.db")
    try:
        first_applied = apply_migrations(db)
        second_applied = apply_migrations(db)

        assert first_applied == [1, 2, 3, 4, 5, 6, 7, 8, 9]
        assert second_applied == []

        conn = db.connection
        journal = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        busy = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
        assert str(journal).lower() == "wal"
        assert int(fk) == 1
        assert int(busy) == 5000

        # Verify Pass 2 & Pass 3 schema tables & default seed rows
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        assert {
            "shield_rules",
            "web_memory",
            "web_memory_fts",
            "memory_exclusions",
            "redaction_rules",
            "app_settings",
            "site_permissions",
            "downloads",
            "adblock_domains",
            "adblock_bypasses",
        } <= tables
        oauth_cnt = conn.execute(
            "SELECT COUNT(*) FROM shield_rules WHERE rule_kind = 'oauth_allowlist'"
        ).fetchone()[0]
        excl_cnt = conn.execute("SELECT COUNT(*) FROM memory_exclusions").fetchone()[0]
        redact_cnt = conn.execute("SELECT COUNT(*) FROM redaction_rules").fetchone()[0]
        assert int(oauth_cnt) >= 8
        assert int(excl_cnt) >= 10
        assert int(redact_cnt) == 4
    finally:
        db.close()


def test_first_run_seed_is_idempotent(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "seed.db")
    try:
        apply_migrations(db)
        assert seed_defaults_if_empty(db) is True
        assert seed_defaults_if_empty(db) is False

        repo = BrowserRepository(db)
        workspaces = repo.list_workspaces("persistent")
        assert [(w.name, w.accent_hex) for w in workspaces] == [
            ("Work", "#00E5FF"),
            ("Lab", "#A855F7"),
            ("Personal", "#22C55E"),
        ]
        assert len(repo.list_favorites(workspace_id=None)) == 3
        for ws in workspaces:
            assert len(repo.list_favorites(workspace_id=ws.id)) >= 1
            assert len(repo.list_tabs(ws.id)) == 1
        assert len(repo.list_side_apps()) == 3
    finally:
        db.close()


def test_tab_lifecycle_move_and_cascade_delete(service: BrowserService) -> None:
    work, lab, _personal = service.list_workspaces("persistent")

    t2 = service.open_tab(work.id, "example.com", "Example")
    assert t2.url == "https://example.com"
    assert service.get_active_tab(work.id).id == t2.id

    # Move tab from Work into Lab
    moved = service.move_tab(t2.id, lab.id, 0)
    assert moved is not None
    assert moved.workspace_id == lab.id
    lab_tabs = service.list_tabs(lab.id)
    assert lab_tabs[0].id == t2.id

    # Close and reopen via Ctrl+Shift+T stack
    service.close_tab(t2.id)
    assert all(t.id != t2.id for t in service.list_tabs(lab.id))
    reopened = service.reopen_closed_tab()
    assert reopened is not None
    assert reopened.workspace_id == lab.id
    assert reopened.url == "https://example.com"

    # Ephemeral promote & archive
    ephem = service.create_ephemeral_workspace("Incident 42", "https://status.example.com")
    assert ephem.kind == "ephemeral"
    service.open_tab(ephem.id, "https://logs.example.com", "Logs")

    mission = service.archive_ephemeral_workspace(ephem.id)
    assert mission is not None
    assert mission.name == "Incident 42"
    archived_tabs = json.loads(mission.tabs_json)
    assert len(archived_tabs) == 2
    assert service.get_workspace(ephem.id) is None

    ephem2 = service.create_ephemeral_workspace("Keep Me")
    promoted = service.promote_ephemeral_workspace(ephem2.id)
    assert promoted is not None
    assert promoted.kind == "persistent"
    assert promoted.profile_key == f"ws_{ephem2.id}"


def test_transaction_rollback_on_error(db: DatabaseManager) -> None:
    repo = BrowserRepository(db)
    initial_count = len(repo.list_workspaces())
    with pytest.raises(RuntimeError):
        with db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO workspaces
                    (name, kind, accent_hex, profile_key, is_hibernated, sort_order, created_at)
                VALUES ('RolledBack', 'persistent', '#FFFFFF', 'rollback_key', 0, 99, '2026-01-01')
                """
            )
            raise RuntimeError("Force rollback")
    assert len(repo.list_workspaces()) == initial_count


def test_side_app_mode_persistence(service: BrowserService) -> None:
    apps = service.list_side_apps()
    notes = apps[0]
    assert notes.view_mode == "mobile"
    toggled = service.toggle_side_app_view_mode(notes.id)
    assert toggled is not None
    assert toggled.view_mode == "desktop"
    reloaded = service.get_side_app(notes.id)
    assert reloaded is not None and reloaded.view_mode == "desktop"
