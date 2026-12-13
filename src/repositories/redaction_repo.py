"""SQLite repository for configurable evidence redaction rules."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.core.models import RedactionRule
from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_rule(row: sqlite3.Row) -> RedactionRule:
    return RedactionRule(
        id=int(row["id"]),
        name=str(row["name"]),
        pattern=str(row["pattern"]),
        is_regex=bool(row["is_regex"]),
        enabled=bool(row["enabled"]),
        created_at=str(row["created_at"]),
    )


class RedactionRepository:
    """Data-access layer for the SQLite `redaction_rules` table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_rules(self, *, enabled_only: bool = True) -> list[RedactionRule]:
        where = "WHERE enabled = 1" if enabled_only else ""
        rows = self.db.connection.execute(
            f"SELECT * FROM redaction_rules {where} ORDER BY id ASC"
        ).fetchall()
        return [_row_to_rule(r) for r in rows]

    def upsert_rule(
        self,
        name: str,
        pattern: str,
        *,
        is_regex: bool = True,
        enabled: bool = True,
    ) -> RedactionRule:
        clean_name = name.strip()
        clean_pattern = pattern.strip()
        if not clean_name or not clean_pattern:
            raise ValueError("Redaction rule name and pattern cannot be empty")
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO redaction_rules (name, pattern, is_regex, enabled, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    pattern = excluded.pattern,
                    is_regex = excluded.is_regex,
                    enabled = excluded.enabled
                """,
                (clean_name, clean_pattern, int(is_regex), int(enabled), now),
            )
            row = tx.execute(
                "SELECT * FROM redaction_rules WHERE name = ?",
                (clean_name,),
            ).fetchone()
        assert row is not None
        return _row_to_rule(row)

    def add_keyword(self, keyword: str, *, name: str | None = None) -> RedactionRule:
        kw = keyword.strip()
        if not kw:
            raise ValueError("Keyword cannot be empty")
        rule_name = (name or f"kw_{kw.lower()[:24]}").strip()
        return self.upsert_rule(rule_name, kw, is_regex=False, enabled=True)

    def set_enabled(self, rule_id: int, enabled: bool) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute(
                "UPDATE redaction_rules SET enabled = ? WHERE id = ?",
                (int(enabled), rule_id),
            )
        return cur.rowcount > 0

    def delete_rule(self, rule_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM redaction_rules WHERE id = ?", (rule_id,))
        return cur.rowcount > 0
