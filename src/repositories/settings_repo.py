"""SQLite repository for key-value Bowser app settings."""

from __future__ import annotations

from datetime import datetime, timezone

from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SettingsRepository:
    """Data-access layer for the SQLite `app_settings` table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get(self, key: str) -> str | None:
        row = self.db.connection.execute(
            "SELECT value FROM app_settings WHERE key = ?",
            (key,),
        ).fetchone()
        return str(row["value"]) if row is not None else None

    def get_all(self) -> dict[str, str]:
        rows = self.db.connection.execute("SELECT key, value FROM app_settings").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    def set(self, key: str, value: str) -> None:
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, value, now),
            )

    def set_many(self, values: dict[str, str]) -> None:
        if not values:
            return
        now = _utc_now_iso()
        with self.db.transaction() as tx:
            for key, value in values.items():
                tx.execute(
                    """
                    INSERT INTO app_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        updated_at = excluded.updated_at
                    """,
                    (key, value, now),
                )
