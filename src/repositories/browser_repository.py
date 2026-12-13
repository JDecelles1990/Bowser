"""SQLite repository providing atomic CRUD over Bowser tables."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.core.models import (
    ArchivedMission,
    Favorite,
    SideApp,
    SideAppViewMode,
    Tab,
    Workspace,
    WorkspaceKind,
)
from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_workspace(row: sqlite3.Row) -> Workspace:
    return Workspace(
        id=int(row["id"]),
        name=str(row["name"]),
        kind=row["kind"],
        accent_hex=str(row["accent_hex"]),
        profile_key=str(row["profile_key"]),
        is_hibernated=bool(row["is_hibernated"]),
        sort_order=int(row["sort_order"]),
        created_at=str(row["created_at"]),
    )


def _row_to_tab(row: sqlite3.Row) -> Tab:
    return Tab(
        id=int(row["id"]),
        workspace_id=int(row["workspace_id"]),
        title=str(row["title"]),
        url=str(row["url"]),
        thumbnail_path=row["thumbnail_path"],
        is_active=bool(row["is_active"]),
        sort_order=int(row["sort_order"]),
        last_accessed_at=str(row["last_accessed_at"]),
    )


def _row_to_favorite(row: sqlite3.Row) -> Favorite:
    ws_id = row["workspace_id"]
    return Favorite(
        id=int(row["id"]),
        workspace_id=int(ws_id) if ws_id is not None else None,
        title=str(row["title"]),
        url=str(row["url"]),
        icon_emoji=str(row["icon_emoji"]),
        sort_order=int(row["sort_order"]),
    )


def _row_to_side_app(row: sqlite3.Row) -> SideApp:
    return SideApp(
        id=int(row["id"]),
        title=str(row["title"]),
        url=str(row["url"]),
        icon_emoji=str(row["icon_emoji"]),
        view_mode=row["view_mode"],
        sort_order=int(row["sort_order"]),
    )


def _row_to_archived_mission(row: sqlite3.Row) -> ArchivedMission:
    return ArchivedMission(
        id=int(row["id"]),
        name=str(row["name"]),
        tabs_json=str(row["tabs_json"]),
        archived_at=str(row["archived_at"]),
    )


class BrowserRepository:
    """Typed repository backed by DatabaseManager."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    def list_workspaces(self, kind: WorkspaceKind | None = None) -> list[Workspace]:
        conn = self.db.connection
        if kind is None:
            rows = conn.execute(
                "SELECT * FROM workspaces ORDER BY kind ASC, sort_order ASC, id ASC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM workspaces WHERE kind = ? ORDER BY sort_order ASC, id ASC",
                (kind,),
            ).fetchall()
        return [_row_to_workspace(row) for row in rows]

    def get_workspace(self, workspace_id: int) -> Workspace | None:
        row = self.db.connection.execute(
            "SELECT * FROM workspaces WHERE id = ?",
            (workspace_id,),
        ).fetchone()
        return _row_to_workspace(row) if row is not None else None

    def create_workspace(
        self,
        *,
        name: str,
        kind: WorkspaceKind,
        accent_hex: str,
        profile_key: str,
        sort_order: int | None = None,
    ) -> Workspace:
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            if sort_order is None:
                row = tx.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM workspaces WHERE kind = ?",
                    (kind,),
                ).fetchone()
                sort_order = int(row["next_order"]) if row is not None else 0
            cur = tx.execute(
                """
                INSERT INTO workspaces
                    (name, kind, accent_hex, profile_key, is_hibernated, sort_order, created_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (name, kind, accent_hex, profile_key, sort_order, now),
            )
            ws_id = int(cur.lastrowid)
        created = self.get_workspace(ws_id)
        assert created is not None
        return created

    def update_workspace(
        self,
        workspace_id: int,
        *,
        name: str | None = None,
        kind: WorkspaceKind | None = None,
        accent_hex: str | None = None,
        profile_key: str | None = None,
        is_hibernated: bool | None = None,
        sort_order: int | None = None,
    ) -> Workspace | None:
        fields: list[str] = []
        values: list[object] = []
        if name is not None:
            fields.append("name = ?")
            values.append(name)
        if kind is not None:
            fields.append("kind = ?")
            values.append(kind)
        if accent_hex is not None:
            fields.append("accent_hex = ?")
            values.append(accent_hex)
        if profile_key is not None:
            fields.append("profile_key = ?")
            values.append(profile_key)
        if is_hibernated is not None:
            fields.append("is_hibernated = ?")
            values.append(1 if is_hibernated else 0)
        if sort_order is not None:
            fields.append("sort_order = ?")
            values.append(sort_order)

        if fields:
            values.append(workspace_id)
            with self.db.transaction() as tx:
                tx.execute(
                    f"UPDATE workspaces SET {', '.join(fields)} WHERE id = ?",
                    tuple(values),
                )
        return self.get_workspace(workspace_id)

    def delete_workspace(self, workspace_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------

    def list_tabs(self, workspace_id: int) -> list[Tab]:
        rows = self.db.connection.execute(
            "SELECT * FROM tabs WHERE workspace_id = ? ORDER BY sort_order ASC, id ASC",
            (workspace_id,),
        ).fetchall()
        return [_row_to_tab(row) for row in rows]

    def list_all_tabs(self) -> list[Tab]:
        rows = self.db.connection.execute(
            "SELECT * FROM tabs ORDER BY workspace_id ASC, sort_order ASC, id ASC"
        ).fetchall()
        return [_row_to_tab(row) for row in rows]

    def get_tab(self, tab_id: int) -> Tab | None:
        row = self.db.connection.execute(
            "SELECT * FROM tabs WHERE id = ?",
            (tab_id,),
        ).fetchone()
        return _row_to_tab(row) if row is not None else None

    def create_tab(
        self,
        *,
        workspace_id: int,
        title: str,
        url: str,
        is_active: bool = True,
        thumbnail_path: str | None = None,
        sort_order: int | None = None,
    ) -> Tab:
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            if sort_order is None:
                row = tx.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM tabs WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchone()
                sort_order = int(row["next_order"]) if row is not None else 0
            if is_active:
                tx.execute(
                    "UPDATE tabs SET is_active = 0 WHERE workspace_id = ?",
                    (workspace_id,),
                )
            cur = tx.execute(
                """
                INSERT INTO tabs
                    (workspace_id, title, url, thumbnail_path, is_active, sort_order, last_accessed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (workspace_id, title, url, thumbnail_path, 1 if is_active else 0, sort_order, now),
            )
            tab_id = int(cur.lastrowid)
        created = self.get_tab(tab_id)
        assert created is not None
        return created

    def set_active_tab(self, workspace_id: int, tab_id: int) -> Tab | None:
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            tx.execute("UPDATE tabs SET is_active = 0 WHERE workspace_id = ?", (workspace_id,))
            tx.execute(
                "UPDATE tabs SET is_active = 1, last_accessed_at = ? WHERE id = ? AND workspace_id = ?",
                (now, tab_id, workspace_id),
            )
        return self.get_tab(tab_id)

    def update_tab(
        self,
        tab_id: int,
        *,
        title: str | None = None,
        url: str | None = None,
        thumbnail_path: str | None = None,
        touch_accessed: bool = False,
    ) -> Tab | None:
        fields: list[str] = []
        values: list[object] = []
        if title is not None:
            fields.append("title = ?")
            values.append(title)
        if url is not None:
            fields.append("url = ?")
            values.append(url)
        if thumbnail_path is not None:
            fields.append("thumbnail_path = ?")
            values.append(thumbnail_path)
        if touch_accessed:
            fields.append("last_accessed_at = ?")
            values.append(_utc_now_iso())

        if fields:
            values.append(tab_id)
            with self.db.transaction() as tx:
                tx.execute(
                    f"UPDATE tabs SET {', '.join(fields)} WHERE id = ?",
                    tuple(values),
                )
        return self.get_tab(tab_id)

    def move_tab(
        self,
        tab_id: int,
        target_workspace_id: int,
        target_index: int | None = None,
    ) -> Tab | None:
        """Move or reorder a tab within or across workspaces atomically."""
        with self.db.transaction() as tx:
            row = tx.execute("SELECT * FROM tabs WHERE id = ?", (tab_id,)).fetchone()
            if row is None:
                return None
            source_ws_id = int(row["workspace_id"])
            was_active = bool(row["is_active"])

            if source_ws_id == target_workspace_id:
                siblings = tx.execute(
                    "SELECT id FROM tabs WHERE workspace_id = ? ORDER BY sort_order ASC, id ASC",
                    (source_ws_id,),
                ).fetchall()
                ids = [int(r["id"]) for r in siblings if int(r["id"]) != tab_id]
                insert_at = len(ids) if target_index is None else max(0, min(target_index, len(ids)))
                ids.insert(insert_at, tab_id)
                for idx, tid in enumerate(ids):
                    tx.execute("UPDATE tabs SET sort_order = ? WHERE id = ?", (idx, tid))
            else:
                src_rows = tx.execute(
                    "SELECT id, is_active FROM tabs WHERE workspace_id = ? AND id != ? ORDER BY sort_order ASC, id ASC",
                    (source_ws_id, tab_id),
                ).fetchall()
                for idx, r in enumerate(src_rows):
                    tx.execute("UPDATE tabs SET sort_order = ? WHERE id = ?", (idx, int(r["id"])))
                if was_active and src_rows:
                    tx.execute(
                        "UPDATE tabs SET is_active = 1 WHERE id = ?",
                        (int(src_rows[0]["id"]),),
                    )

                dst_rows = tx.execute(
                    "SELECT id FROM tabs WHERE workspace_id = ? ORDER BY sort_order ASC, id ASC",
                    (target_workspace_id,),
                ).fetchall()
                dst_ids = [int(r["id"]) for r in dst_rows]
                insert_at = (
                    len(dst_ids) if target_index is None else max(0, min(target_index, len(dst_ids)))
                )
                dst_ids.insert(insert_at, tab_id)

                # Make moved tab active in destination only if destination had no tabs.
                dest_has_active = len(dst_rows) > 0
                tx.execute(
                    "UPDATE tabs SET workspace_id = ?, is_active = ? WHERE id = ?",
                    (target_workspace_id, 0 if dest_has_active else 1, tab_id),
                )
                for idx, tid in enumerate(dst_ids):
                    tx.execute("UPDATE tabs SET sort_order = ? WHERE id = ?", (idx, tid))

        return self.get_tab(tab_id)

    def delete_tab(self, tab_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM tabs WHERE id = ?", (tab_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Favorites
    # ------------------------------------------------------------------

    def list_favorites(self, workspace_id: int | None = None) -> list[Favorite]:
        conn = self.db.connection
        if workspace_id is None:
            rows = conn.execute(
                "SELECT * FROM favorites WHERE workspace_id IS NULL ORDER BY sort_order ASC, id ASC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM favorites WHERE workspace_id = ? ORDER BY sort_order ASC, id ASC",
                (workspace_id,),
            ).fetchall()
        return [_row_to_favorite(row) for row in rows]

    def list_all_favorites(self) -> list[Favorite]:
        rows = self.db.connection.execute(
            "SELECT * FROM favorites ORDER BY workspace_id ASC, sort_order ASC, id ASC"
        ).fetchall()
        return [_row_to_favorite(row) for row in rows]

    def create_favorite(
        self,
        *,
        workspace_id: int | None,
        title: str,
        url: str,
        icon_emoji: str,
        sort_order: int | None = None,
    ) -> Favorite:
        with self.db.transaction() as tx:
            if sort_order is None:
                if workspace_id is None:
                    row = tx.execute(
                        "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM favorites WHERE workspace_id IS NULL"
                    ).fetchone()
                else:
                    row = tx.execute(
                        "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM favorites WHERE workspace_id = ?",
                        (workspace_id,),
                    ).fetchone()
                sort_order = int(row["next_order"]) if row is not None else 0
            cur = tx.execute(
                """
                INSERT INTO favorites (workspace_id, title, url, icon_emoji, sort_order)
                VALUES (?, ?, ?, ?, ?)
                """,
                (workspace_id, title, url, icon_emoji, sort_order),
            )
            fav_id = int(cur.lastrowid)
        row = self.db.connection.execute("SELECT * FROM favorites WHERE id = ?", (fav_id,)).fetchone()
        assert row is not None
        return _row_to_favorite(row)

    def delete_favorite(self, favorite_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM favorites WHERE id = ?", (favorite_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Side Apps
    # ------------------------------------------------------------------

    def list_side_apps(self) -> list[SideApp]:
        rows = self.db.connection.execute(
            "SELECT * FROM side_apps ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        return [_row_to_side_app(row) for row in rows]

    def get_side_app(self, side_app_id: int) -> SideApp | None:
        row = self.db.connection.execute(
            "SELECT * FROM side_apps WHERE id = ?",
            (side_app_id,),
        ).fetchone()
        return _row_to_side_app(row) if row is not None else None

    def create_side_app(
        self,
        *,
        title: str,
        url: str,
        icon_emoji: str = "🌐",
        view_mode: SideAppViewMode = "mobile",
        sort_order: int | None = None,
    ) -> SideApp:
        with self.db.transaction() as tx:
            if sort_order is None:
                row = tx.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM side_apps"
                ).fetchone()
                sort_order = int(row["next_order"]) if row is not None else 0
            cur = tx.execute(
                """
                INSERT INTO side_apps (title, url, icon_emoji, view_mode, sort_order)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, url, icon_emoji, view_mode, sort_order),
            )
            app_id = int(cur.lastrowid)
        created = self.get_side_app(app_id)
        assert created is not None
        return created

    def update_side_app_view_mode(
        self,
        side_app_id: int,
        view_mode: SideAppViewMode,
    ) -> SideApp | None:
        with self.db.transaction() as tx:
            tx.execute(
                "UPDATE side_apps SET view_mode = ? WHERE id = ?",
                (view_mode, side_app_id),
            )
        return self.get_side_app(side_app_id)

    def delete_side_app(self, side_app_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM side_apps WHERE id = ?", (side_app_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Archived Missions
    # ------------------------------------------------------------------

    def list_archived_missions(self) -> list[ArchivedMission]:
        rows = self.db.connection.execute(
            "SELECT * FROM archived_missions ORDER BY id DESC"
        ).fetchall()
        return [_row_to_archived_mission(row) for row in rows]

    def create_archived_mission(self, *, name: str, tabs_json: str) -> ArchivedMission:
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            cur = tx.execute(
                """
                INSERT INTO archived_missions (name, tabs_json, archived_at)
                VALUES (?, ?, ?)
                """,
                (name, tabs_json, now),
            )
            mission_id = int(cur.lastrowid)
        row = self.db.connection.execute(
            "SELECT * FROM archived_missions WHERE id = ?",
            (mission_id,),
        ).fetchone()
        assert row is not None
        return _row_to_archived_mission(row)

    def delete_archived_mission(self, mission_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM archived_missions WHERE id = ?", (mission_id,))
            return cur.rowcount > 0
