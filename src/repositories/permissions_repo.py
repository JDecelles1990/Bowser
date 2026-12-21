"""SQLite repository for per-origin site permission rules."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.core.permissions import PermissionDecision, PermissionType, SitePermissionRule
from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_rule(row: sqlite3.Row) -> SitePermissionRule:
    return SitePermissionRule(
        id=int(row["id"]),
        origin=str(row["origin"]),
        permission_type=row["permission_type"],
        decision=row["decision"],
        updated_at=str(row["updated_at"]),
    )


class PermissionsRepository:
    """Data-access layer for the SQLite `site_permissions` table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_rule(self, origin: str, permission_type: PermissionType) -> SitePermissionRule | None:
        row = self.db.connection.execute(
            "SELECT * FROM site_permissions WHERE origin = ? AND permission_type = ?",
            (origin, permission_type),
        ).fetchone()
        return _row_to_rule(row) if row is not None else None

    def list_rules(self) -> list[SitePermissionRule]:
        rows = self.db.connection.execute(
            "SELECT * FROM site_permissions ORDER BY origin ASC, permission_type ASC"
        ).fetchall()
        return [_row_to_rule(r) for r in rows]

    def upsert_rule(
        self,
        origin: str,
        permission_type: PermissionType,
        decision: PermissionDecision,
    ) -> SitePermissionRule:
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO site_permissions (origin, permission_type, decision, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(origin, permission_type) DO UPDATE SET
                    decision = excluded.decision,
                    updated_at = excluded.updated_at
                """,
                (origin, permission_type, decision, now),
            )
            row = tx.execute(
                "SELECT * FROM site_permissions WHERE origin = ? AND permission_type = ?",
                (origin, permission_type),
            ).fetchone()
        assert row is not None
        return _row_to_rule(row)

    def delete_rule(self, rule_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM site_permissions WHERE id = ?", (rule_id,))
        return cur.rowcount > 0

    def delete_by_origin_type(self, origin: str, permission_type: PermissionType) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute(
                "DELETE FROM site_permissions WHERE origin = ? AND permission_type = ?",
                (origin, permission_type),
            )
        return cur.rowcount > 0
