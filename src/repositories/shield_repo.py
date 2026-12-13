"""SQLite repository for Read-Only Shield and OAuth allowlist rules."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.core.models import ShieldRule, ShieldRuleKind
from src.core.shield_policy import normalize_hostname
from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_shield_rule(row: sqlite3.Row) -> ShieldRule:
    return ShieldRule(
        id=int(row["id"]),
        domain_pattern=str(row["domain_pattern"]),
        rule_kind=row["rule_kind"],
        path_prefix=str(row["path_prefix"]),
        enabled=bool(row["enabled"]),
        created_at=str(row["created_at"]),
    )


class ShieldRepository:
    """Data-access layer for the SQLite `shield_rules` table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_rules(
        self,
        *,
        enabled_only: bool = True,
        rule_kind: ShieldRuleKind | None = None,
    ) -> list[ShieldRule]:
        clauses: list[str] = []
        params: list[object] = []
        if enabled_only:
            clauses.append("enabled = 1")
        if rule_kind is not None:
            clauses.append("rule_kind = ?")
            params.append(rule_kind)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.connection.execute(
            f"SELECT * FROM shield_rules {where} ORDER BY id ASC",
            params,
        ).fetchall()
        return [_row_to_shield_rule(r) for r in rows]

    def upsert_rule(
        self,
        domain_pattern: str,
        rule_kind: ShieldRuleKind,
        *,
        path_prefix: str = "",
        enabled: bool = True,
    ) -> ShieldRule:
        normalized = normalize_hostname(domain_pattern) or domain_pattern.strip().lower()
        prefix = path_prefix.strip()
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO shield_rules
                    (domain_pattern, rule_kind, path_prefix, enabled, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(domain_pattern, rule_kind, path_prefix) DO UPDATE SET
                    enabled = excluded.enabled
                """,
                (normalized, rule_kind, prefix, int(enabled), now),
            )
            row = tx.execute(
                """
                SELECT * FROM shield_rules
                WHERE domain_pattern = ? AND rule_kind = ? AND path_prefix = ?
                """,
                (normalized, rule_kind, prefix),
            ).fetchone()
        assert row is not None
        return _row_to_shield_rule(row)

    def delete_rule(
        self,
        domain_pattern: str,
        *,
        rule_kind: ShieldRuleKind = "shield",
        path_prefix: str = "",
    ) -> bool:
        normalized = normalize_hostname(domain_pattern) or domain_pattern.strip().lower()
        with self.db.transaction() as tx:
            cur = tx.execute(
                """
                DELETE FROM shield_rules
                WHERE domain_pattern = ? AND rule_kind = ? AND path_prefix = ?
                """,
                (normalized, rule_kind, path_prefix.strip()),
            )
        return cur.rowcount > 0

    def is_domain_shielded(self, domain_pattern: str) -> bool:
        normalized = normalize_hostname(domain_pattern)
        if not normalized:
            return False
        row = self.db.connection.execute(
            """
            SELECT 1 FROM shield_rules
            WHERE domain_pattern = ? AND rule_kind = 'shield' AND enabled = 1
            LIMIT 1
            """,
            (normalized,),
        ).fetchone()
        return row is not None
