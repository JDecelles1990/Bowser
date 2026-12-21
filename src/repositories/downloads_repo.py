"""SQLite repository for persistent browser download records."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.core.models import DownloadRecord, DownloadState
from src.database.connection import DatabaseManager


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_download(row: sqlite3.Row) -> DownloadRecord:
    ws_id = row["workspace_id"]
    finished = row["finished_at"]
    return DownloadRecord(
        id=int(row["id"]),
        filename=str(row["filename"]),
        url=str(row["url"]),
        file_path=str(row["file_path"]),
        mime_type=str(row["mime_type"] or ""),
        total_bytes=int(row["total_bytes"]),
        received_bytes=int(row["received_bytes"]),
        state=row["state"],
        workspace_id=int(ws_id) if ws_id is not None else None,
        started_at=str(row["started_at"]),
        finished_at=str(finished) if finished is not None else None,
        is_ephemeral=False,
    )


class DownloadsRepository:
    """Data-access layer for the SQLite `downloads` table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def insert(
        self,
        *,
        filename: str,
        url: str,
        file_path: str,
        mime_type: str = "",
        total_bytes: int = 0,
        received_bytes: int = 0,
        state: DownloadState = "in_progress",
        workspace_id: int | None = None,
        started_at: str | None = None,
    ) -> DownloadRecord:
        ts = started_at or _utc_now_iso()
        with self.db.transaction() as tx:
            cur = tx.execute(
                """
                INSERT INTO downloads
                    (filename, url, file_path, mime_type, total_bytes, received_bytes,
                     state, workspace_id, started_at, finished_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    filename,
                    url,
                    file_path,
                    mime_type,
                    max(0, int(total_bytes)),
                    max(0, int(received_bytes)),
                    state,
                    workspace_id,
                    ts,
                ),
            )
            did = int(cur.lastrowid)
        rec = self.get(did)
        assert rec is not None
        return rec

    def get(self, download_id: int) -> DownloadRecord | None:
        row = self.db.connection.execute(
            "SELECT * FROM downloads WHERE id = ?",
            (download_id,),
        ).fetchone()
        return _row_to_download(row) if row is not None else None

    def update_progress(
        self,
        download_id: int,
        received_bytes: int,
        total_bytes: int | None = None,
    ) -> None:
        with self.db.transaction() as tx:
            if total_bytes is not None:
                tx.execute(
                    "UPDATE downloads SET received_bytes = ?, total_bytes = ? WHERE id = ?",
                    (max(0, int(received_bytes)), max(0, int(total_bytes)), download_id),
                )
            else:
                tx.execute(
                    "UPDATE downloads SET received_bytes = ? WHERE id = ?",
                    (max(0, int(received_bytes)), download_id),
                )

    def update_state(
        self,
        download_id: int,
        state: DownloadState,
        *,
        received_bytes: int | None = None,
        total_bytes: int | None = None,
        finished_at: str | None = None,
    ) -> DownloadRecord | None:
        fields = ["state = ?"]
        values: list[object] = [state]
        if received_bytes is not None:
            fields.append("received_bytes = ?")
            values.append(max(0, int(received_bytes)))
        if total_bytes is not None:
            fields.append("total_bytes = ?")
            values.append(max(0, int(total_bytes)))
        if finished_at is not None:
            fields.append("finished_at = ?")
            values.append(finished_at)
        values.append(download_id)
        with self.db.transaction() as tx:
            tx.execute(
                f"UPDATE downloads SET {', '.join(fields)} WHERE id = ?",
                tuple(values),
            )
        return self.get(download_id)

    def list_recent(self, limit: int = 100) -> list[DownloadRecord]:
        rows = self.db.connection.execute(
            "SELECT * FROM downloads ORDER BY started_at DESC, id DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [_row_to_download(r) for r in rows]

    def delete_item(self, download_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM downloads WHERE id = ?", (download_id,))
        return cur.rowcount > 0

    def clear_completed(self) -> int:
        with self.db.transaction() as tx:
            cur = tx.execute(
                "DELETE FROM downloads WHERE state IN ('completed', 'cancelled', 'interrupted')"
            )
        return int(cur.rowcount)
