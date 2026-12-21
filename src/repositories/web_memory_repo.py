"""SQLite FTS5 + embedding repository for Bowser Web Memory."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from typing import Sequence

from src.core.models import MemoryExclusion, WebMemoryEntry
from src.database.connection import DatabaseManager

_FTS_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_fts5_query(raw_query: str) -> str:
    """Convert raw user search text into a safe FTS5 prefix query ('' if no word tokens)."""
    tokens = _FTS_TOKEN_RE.findall(raw_query or "")
    if not tokens:
        return ""
    # Quote every token so FTS5 operators (AND/OR/NOT/NEAR) or symbols never syntax-error.
    return " ".join(f'"{tok}"*' for tok in tokens[:16])


def _row_to_entry(row: sqlite3.Row) -> WebMemoryEntry:
    return WebMemoryEntry(
        id=int(row["id"]),
        url=str(row["url"]),
        domain=str(row["domain"]),
        workspace_id=int(row["workspace_id"]) if row["workspace_id"] is not None else None,
        title=str(row["title"]),
        content_text=str(row["content_text"]),
        content_sha256=str(row["content_sha256"]),
        has_embedding=row["embedding_blob"] is not None,
        captured_at=str(row["captured_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_exclusion(row: sqlite3.Row) -> MemoryExclusion:
    return MemoryExclusion(
        id=int(row["id"]),
        domain_pattern=str(row["domain_pattern"]),
        reason=str(row["reason"]),
    )


class WebMemoryRepository:
    """Data-access layer for `web_memory`, `web_memory_fts`, and `memory_exclusions`."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_exclusions(self) -> list[MemoryExclusion]:
        rows = self.db.connection.execute(
            "SELECT * FROM memory_exclusions ORDER BY id ASC"
        ).fetchall()
        return [_row_to_exclusion(r) for r in rows]

    def add_exclusion(self, domain_pattern: str, reason: str) -> MemoryExclusion:
        pat = domain_pattern.strip().lower()
        with self.db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO memory_exclusions (domain_pattern, reason)
                VALUES (?, ?)
                ON CONFLICT(domain_pattern) DO UPDATE SET reason = excluded.reason
                """,
                (pat, reason.strip()),
            )
            row = tx.execute(
                "SELECT * FROM memory_exclusions WHERE domain_pattern = ?",
                (pat,),
            ).fetchone()
        assert row is not None
        return _row_to_exclusion(row)

    def delete_exclusion(self, exclusion_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM memory_exclusions WHERE id = ?", (exclusion_id,))
        return cur.rowcount > 0

    def get_by_url(self, url: str) -> WebMemoryEntry | None:
        row = self.db.connection.execute(
            "SELECT * FROM web_memory WHERE url = ?",
            (url,),
        ).fetchone()
        return _row_to_entry(row) if row is not None else None

    def get_by_id(self, entry_id: int) -> WebMemoryEntry | None:
        row = self.db.connection.execute(
            "SELECT * FROM web_memory WHERE id = ?",
            (entry_id,),
        ).fetchone()
        return _row_to_entry(row) if row is not None else None

    def get_by_ids(self, entry_ids: Sequence[int]) -> dict[int, WebMemoryEntry]:
        if not entry_ids:
            return {}
        placeholders = ",".join("?" for _ in entry_ids)
        rows = self.db.connection.execute(
            f"SELECT * FROM web_memory WHERE id IN ({placeholders})",
            [int(eid) for eid in entry_ids],
        ).fetchall()
        return {int(row["id"]): _row_to_entry(row) for row in rows}

    def get_workspace_meta_map(self) -> dict[int, tuple[str, str]]:
        """Return {workspace_id: (name, accent_hex)} for UI badge hydration."""
        rows = self.db.connection.execute(
            "SELECT id, name, accent_hex FROM workspaces"
        ).fetchall()
        return {int(r["id"]): (str(r["name"]), str(r["accent_hex"])) for r in rows}

    def upsert_if_changed(
        self,
        *,
        url: str,
        domain: str,
        workspace_id: int | None,
        title: str,
        content_text: str,
        content_sha256: str,
    ) -> tuple[WebMemoryEntry, bool]:
        """Insert or update `web_memory` only when content or metadata changes.

        Returns `(entry, content_changed)` where `content_changed=True` signals
        that a new embedding should be generated.
        """
        clean_title = (title or "").strip() or url
        now = _utc_now_iso()

        with self.db.transaction() as tx:
            existing = tx.execute(
                "SELECT * FROM web_memory WHERE url = ?",
                (url,),
            ).fetchone()

            if existing is not None:
                same_sha = str(existing["content_sha256"]) == content_sha256
                same_title = str(existing["title"]) == clean_title
                same_ws = existing["workspace_id"] == workspace_id
                if same_sha and same_title and same_ws:
                    return _row_to_entry(existing), False

                if same_sha:
                    tx.execute(
                        """
                        UPDATE web_memory
                        SET title = ?, workspace_id = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (clean_title, workspace_id, now, int(existing["id"])),
                    )
                    updated = tx.execute(
                        "SELECT * FROM web_memory WHERE id = ?",
                        (int(existing["id"]),),
                    ).fetchone()
                    assert updated is not None
                    return _row_to_entry(updated), False

                tx.execute(
                    """
                    UPDATE web_memory
                    SET domain = ?, workspace_id = ?, title = ?, content_text = ?,
                        content_sha256 = ?, embedding_blob = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        domain,
                        workspace_id,
                        clean_title,
                        content_text,
                        content_sha256,
                        now,
                        int(existing["id"]),
                    ),
                )
                updated = tx.execute(
                    "SELECT * FROM web_memory WHERE id = ?",
                    (int(existing["id"]),),
                ).fetchone()
                assert updated is not None
                return _row_to_entry(updated), True

            cur = tx.execute(
                """
                INSERT INTO web_memory
                    (url, domain, workspace_id, title, content_text, content_sha256,
                     embedding_blob, captured_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (url, domain, workspace_id, clean_title, content_text, content_sha256, now, now),
            )
            new_row = tx.execute(
                "SELECT * FROM web_memory WHERE id = ?",
                (int(cur.lastrowid),),
            ).fetchone()
            assert new_row is not None
            return _row_to_entry(new_row), True

    def update_embedding(
        self,
        entry_id: int,
        expected_sha256: str,
        embedding_blob: bytes,
    ) -> bool:
        """Persist `embedding_blob` only if `content_sha256` still matches."""
        with self.db.transaction() as tx:
            cur = tx.execute(
                """
                UPDATE web_memory
                SET embedding_blob = ?
                WHERE id = ? AND content_sha256 = ?
                """,
                (sqlite3.Binary(embedding_blob), entry_id, expected_sha256),
            )
        return cur.rowcount > 0

    def has_any_embeddings(self) -> bool:
        row = self.db.connection.execute(
            "SELECT 1 FROM web_memory WHERE embedding_blob IS NOT NULL LIMIT 1"
        ).fetchone()
        return row is not None

    def list_embedded_vectors(self) -> list[tuple[int, bytes]]:
        rows = self.db.connection.execute(
            "SELECT id, embedding_blob FROM web_memory WHERE embedding_blob IS NOT NULL"
        ).fetchall()
        return [(int(r["id"]), bytes(r["embedding_blob"])) for r in rows]

    def list_pending_embeddings(self, limit: int = 50) -> list[tuple[int, str, str, str]]:
        """Return `(id, content_sha256, title, content_text)` rows needing embeddings."""
        rows = self.db.connection.execute(
            """
            SELECT id, content_sha256, title, content_text
            FROM web_memory
            WHERE embedding_blob IS NULL
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            (int(r["id"]), str(r["content_sha256"]), str(r["title"]), str(r["content_text"]))
            for r in rows
        ]

    def search_fts(self, query: str, limit: int = 30) -> list[tuple[int, float, str]]:
        """Run FTS5 BM25 search and return `(entry_id, bm25_rank, snippet_html)`."""
        fts_query = sanitize_fts5_query(query)
        if not fts_query:
            return []
        rows = self.db.connection.execute(
            """
            SELECT
                m.id AS id,
                bm25(web_memory_fts, 3.0, 2.0, 1.0) AS rank,
                snippet(web_memory_fts, 2, '<b>', '</b>', '…', 20) AS snip
            FROM web_memory_fts
            JOIN web_memory m ON m.id = web_memory_fts.rowid
            WHERE web_memory_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        return [(int(r["id"]), float(r["rank"]), str(r["snip"] or "")) for r in rows]

    def list_recent(self, limit: int = 20) -> list[WebMemoryEntry]:
        rows = self.db.connection.execute(
            "SELECT * FROM web_memory ORDER BY updated_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_row_to_entry(r) for r in rows]

    def delete_entry(self, entry_id: int) -> bool:
        with self.db.transaction() as tx:
            cur = tx.execute("DELETE FROM web_memory WHERE id = ?", (entry_id,))
        return cur.rowcount > 0
