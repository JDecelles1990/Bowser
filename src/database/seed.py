"""First-run default seed data for Bowser."""

from __future__ import annotations

from datetime import datetime, timezone

from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def seed_defaults_if_empty(db: DatabaseManager) -> bool:
    """Seed 3 persistent workspaces, sample favorites, and 3 side-apps on first run."""
    conn = db.connect()
    count_row = conn.execute("SELECT COUNT(*) AS cnt FROM workspaces").fetchone()
    if count_row is not None and int(count_row["cnt"]) > 0:
        return False

    now = _utc_now_iso()
    with db.transaction() as tx:
        default_workspaces = [
            ("Work", "persistent", "#00E5FF", "work", 0, "Bowser — Work", "https://github.com"),
            (
                "Lab",
                "persistent",
                "#A855F7",
                "lab",
                1,
                "Python 3 Documentation",
                "https://docs.python.org/3/",
            ),
            (
                "Personal",
                "persistent",
                "#22C55E",
                "personal",
                2,
                "Hacker News",
                "https://news.ycombinator.com",
            ),
        ]

        workspace_ids: dict[str, int] = {}
        for name, kind, accent, profile_key, sort_order, tab_title, tab_url in default_workspaces:
            cur = tx.execute(
                """
                INSERT INTO workspaces
                    (name, kind, accent_hex, profile_key, is_hibernated, sort_order, created_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (name, kind, accent, profile_key, sort_order, now),
            )
            ws_id = int(cur.lastrowid)
            workspace_ids[name] = ws_id
            tx.execute(
                """
                INSERT INTO tabs
                    (workspace_id, title, url, thumbnail_path, is_active, sort_order, last_accessed_at)
                VALUES (?, ?, ?, NULL, 1, 0, ?)
                """,
                (ws_id, tab_title, tab_url, now),
            )

        # Global favorites (workspace_id = NULL)
        global_favorites = [
            ("Docs", "https://devdocs.io", "📚", 0),
            ("Search", "https://duckduckgo.com", "🔍", 1),
            ("GitHub", "https://github.com", "🐙", 2),
        ]
        for title, url, emoji, sort_order in global_favorites:
            tx.execute(
                """
                INSERT INTO favorites (workspace_id, title, url, icon_emoji, sort_order)
                VALUES (NULL, ?, ?, ?, ?)
                """,
                (title, url, emoji, sort_order),
            )

        # Workspace-pinned favorites
        workspace_favorites = [
            (workspace_ids["Work"], "Linear", "https://linear.app", "📋", 0),
            (workspace_ids["Work"], "Calendar", "https://calendar.google.com", "📅", 1),
            (workspace_ids["Lab"], "PyPI", "https://pypi.org", "🧪", 0),
            (workspace_ids["Lab"], "MDN", "https://developer.mozilla.org", "⚡", 1),
            (workspace_ids["Personal"], "Music", "https://music.youtube.com", "🎧", 0),
            (workspace_ids["Personal"], "Reading", "https://en.wikipedia.org", "📰", 1),
        ]
        for ws_id, title, url, emoji, sort_order in workspace_favorites:
            tx.execute(
                """
                INSERT INTO favorites (workspace_id, title, url, icon_emoji, sort_order)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ws_id, title, url, emoji, sort_order),
            )

        # 3 sample Side-Apps (mobile + desktop)
        side_apps = [
            ("Notes", "https://keep.google.com", "📝", "mobile", 0),
            ("Music", "https://music.youtube.com", "🎵", "mobile", 1),
            ("AI Chat", "https://chatgpt.com", "✨", "desktop", 2),
        ]
        for title, url, emoji, view_mode, sort_order in side_apps:
            tx.execute(
                """
                INSERT INTO side_apps (title, url, icon_emoji, view_mode, sort_order)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, url, emoji, view_mode, sort_order),
            )

    return True
