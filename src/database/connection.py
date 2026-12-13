"""SQLite connection manager enforcing WAL, foreign keys, and atomic transactions."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class DatabaseManager:
    """Owns a SQLite connection configured with Bowser durability pragmas."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None
        self._tx_depth: int = 0

    def connect(self) -> sqlite3.Connection:
        """Open (or return) the SQLite connection with required PRAGMAs."""
        if self._conn is not None:
            return self._conn

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        self._conn = conn
        return conn

    @property
    def connection(self) -> sqlite3.Connection:
        """Return an active SQLite connection, connecting lazily if needed."""
        return self.connect()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a block inside an atomic SQLite transaction (savepoint-safe)."""
        conn = self.connect()
        if self._tx_depth == 0:
            conn.execute("BEGIN IMMEDIATE")
            self._tx_depth += 1
            try:
                yield conn
            except Exception:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")
            finally:
                self._tx_depth -= 1
        else:
            savepoint = f"sp_{self._tx_depth}"
            conn.execute(f"SAVEPOINT {savepoint}")
            self._tx_depth += 1
            try:
                yield conn
            except Exception:
                conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                conn.execute(f"RELEASE SAVEPOINT {savepoint}")
                raise
            else:
                conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            finally:
                self._tx_depth -= 1

    def close(self) -> None:
        """Close the underlying SQLite connection if open."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._tx_depth = 0
