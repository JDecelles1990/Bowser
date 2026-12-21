"""Versioned, idempotent SQLite schema migrations."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from src.core.adblock_parser import DEFAULT_ADBLOCK_DOMAINS
from src.core.redaction import DEFAULT_REDACTION_RULES
from src.database.connection import DatabaseManager

MigrationFn = Callable[[object], None]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _migrate_001_initial_schema(conn: object) -> None:
    statements = (
        """
        CREATE TABLE IF NOT EXISTS workspaces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('persistent', 'ephemeral')),
            accent_hex TEXT NOT NULL,
            profile_key TEXT NOT NULL UNIQUE,
            is_hibernated INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS tabs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            thumbnail_path TEXT,
            is_active INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0,
            last_accessed_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER REFERENCES workspaces(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            icon_emoji TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS side_apps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            icon_emoji TEXT NOT NULL,
            view_mode TEXT NOT NULL CHECK(view_mode IN ('mobile', 'desktop')) DEFAULT 'mobile',
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS archived_missions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            tabs_json TEXT NOT NULL,
            archived_at TEXT NOT NULL
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_tabs_workspace_sort
            ON tabs(workspace_id, sort_order, id);
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_favorites_workspace_sort
            ON favorites(workspace_id, sort_order, id);
        """,
    )
    for stmt in statements:
        conn.execute(stmt)


def _migrate_002_shield_and_web_memory(conn: object) -> None:
    statements = (
        """
        CREATE TABLE IF NOT EXISTS shield_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            domain_pattern TEXT NOT NULL,
            rule_kind TEXT NOT NULL CHECK(rule_kind IN ('shield', 'oauth_allowlist')),
            path_prefix TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE(domain_pattern, rule_kind, path_prefix)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS web_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL UNIQUE,
            domain TEXT NOT NULL,
            workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            content_text TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            embedding_blob BLOB,
            captured_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_web_memory_domain
            ON web_memory(domain);
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_web_memory_updated
            ON web_memory(updated_at DESC);
        """,
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS web_memory_fts USING fts5(
            title,
            domain,
            content_text,
            content='web_memory',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );
        """,
        """
        CREATE TRIGGER IF NOT EXISTS web_memory_ai AFTER INSERT ON web_memory BEGIN
            INSERT INTO web_memory_fts(rowid, title, domain, content_text)
            VALUES (new.id, new.title, new.domain, new.content_text);
        END;
        """,
        """
        CREATE TRIGGER IF NOT EXISTS web_memory_ad AFTER DELETE ON web_memory BEGIN
            INSERT INTO web_memory_fts(web_memory_fts, rowid, title, domain, content_text)
            VALUES ('delete', old.id, old.title, old.domain, old.content_text);
        END;
        """,
        """
        CREATE TRIGGER IF NOT EXISTS web_memory_au AFTER UPDATE OF title, domain, content_text ON web_memory BEGIN
            INSERT INTO web_memory_fts(web_memory_fts, rowid, title, domain, content_text)
            VALUES ('delete', old.id, old.title, old.domain, old.content_text);
            INSERT INTO web_memory_fts(rowid, title, domain, content_text)
            VALUES (new.id, new.title, new.domain, new.content_text);
        END;
        """,
        """
        CREATE TABLE IF NOT EXISTS memory_exclusions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            domain_pattern TEXT NOT NULL UNIQUE,
            reason TEXT NOT NULL
        );
        """,
    )
    for stmt in statements:
        conn.execute(stmt)

    now = _utc_now_iso()
    default_oauth_rules = (
        ("login.microsoftonline.com", ""),
        ("accounts.google.com", ""),
        ("oauth2.googleapis.com", ""),
        ("*.okta.com", ""),
        ("*.auth0.com", ""),
        ("github.com", "/login/oauth"),
        ("*", "/oauth/"),
        ("*", "/oauth2/"),
        ("*", "/sso/"),
        ("*", "/saml/"),
        ("*", "/connect/token"),
    )
    for domain_pattern, path_prefix in default_oauth_rules:
        conn.execute(
            """
            INSERT OR IGNORE INTO shield_rules
                (domain_pattern, rule_kind, path_prefix, enabled, created_at)
            VALUES (?, 'oauth_allowlist', ?, 1, ?)
            """,
            (domain_pattern, path_prefix, now),
        )

    default_exclusions = (
        ("login.*", "Auth / login subdomain"),
        ("auth.*", "Authentication endpoint"),
        ("sso.*", "Single Sign-On portal"),
        ("vault.*", "Secrets vault"),
        ("accounts.google.com", "Google Sign-In"),
        ("login.microsoftonline.com", "Microsoft Entra ID Sign-In"),
        ("*.okta.com", "Okta SSO"),
        ("*.auth0.com", "Auth0 SSO"),
        ("*.1password.com", "1Password vault"),
        ("*.bitwarden.com", "Bitwarden vault"),
        ("*.lastpass.com", "LastPass vault"),
        ("localhost", "Localhost dev/admin endpoint"),
        ("127.0.0.1", "Loopback dev/admin endpoint"),
    )
    for pattern, reason in default_exclusions:
        conn.execute(
            """
            INSERT OR IGNORE INTO memory_exclusions (domain_pattern, reason)
            VALUES (?, ?)
            """,
            (pattern, reason),
        )


def _migrate_003_redaction_rules(conn: object) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS redaction_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            pattern TEXT NOT NULL,
            is_regex INTEGER NOT NULL DEFAULT 1,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """
    )
    now = _utc_now_iso()
    for name, pattern, is_regex in DEFAULT_REDACTION_RULES:
        conn.execute(
            """
            INSERT OR IGNORE INTO redaction_rules
                (name, pattern, is_regex, enabled, created_at)
            VALUES (?, ?, ?, 1, ?)
            """,
            (name, pattern, int(is_regex), now),
        )


def _migrate_004_tab_favicons(conn: object) -> None:
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(tabs)").fetchall()}
    if "favicon_path" not in cols:
        conn.execute("ALTER TABLE tabs ADD COLUMN favicon_path TEXT DEFAULT ''")


def _migrate_005_side_app_favicons(conn: object) -> None:
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(side_apps)").fetchall()}
    if "favicon_path" not in cols:
        conn.execute("ALTER TABLE side_apps ADD COLUMN favicon_path TEXT NOT NULL DEFAULT ''")


def _migrate_006_settings_and_permissions(conn: object) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS site_permissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            origin TEXT NOT NULL,
            permission_type TEXT NOT NULL,
            decision TEXT NOT NULL CHECK (decision IN ('allow', 'deny')),
            updated_at TEXT NOT NULL,
            UNIQUE(origin, permission_type)
        );
        """
    )


def _migrate_007_downloads(conn: object) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS downloads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            url TEXT NOT NULL,
            file_path TEXT NOT NULL,
            mime_type TEXT NOT NULL DEFAULT '',
            total_bytes INTEGER NOT NULL DEFAULT 0,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT 'in_progress',
            workspace_id INTEGER NULL REFERENCES workspaces(id) ON DELETE SET NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT NULL
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_downloads_started_at ON downloads(started_at DESC);"
    )


def _migrate_008_favorite_favicons(conn: object) -> None:
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(favorites)").fetchall()}
    if "favicon_path" not in cols:
        conn.execute("ALTER TABLE favorites ADD COLUMN favicon_path TEXT NOT NULL DEFAULT ''")


def _migrate_009_adblock_rules(conn: object) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS adblock_domains (
            domain TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS adblock_bypasses (
            domain TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        """
    )
    now = _utc_now_iso()
    for domain in DEFAULT_ADBLOCK_DOMAINS:
        conn.execute(
            """
            INSERT OR IGNORE INTO adblock_domains (domain, source, created_at)
            VALUES (?, 'builtin', ?)
            """,
            (domain, now),
        )


MIGRATIONS: tuple[tuple[int, str, MigrationFn], ...] = (
    (1, "001_initial_schema", _migrate_001_initial_schema),
    (2, "002_shield_and_web_memory", _migrate_002_shield_and_web_memory),
    (3, "003_redaction_rules", _migrate_003_redaction_rules),
    (4, "004_tab_favicons", _migrate_004_tab_favicons),
    (5, "005_side_app_favicons", _migrate_005_side_app_favicons),
    (6, "006_settings_and_permissions", _migrate_006_settings_and_permissions),
    (7, "007_downloads", _migrate_007_downloads),
    (8, "008_favorite_favicons", _migrate_008_favorite_favicons),
    (9, "009_adblock_rules", _migrate_009_adblock_rules),
)


def apply_migrations(db: DatabaseManager) -> list[int]:
    """Apply any pending schema migrations idempotently and return applied versions."""
    conn = db.connect()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );
        """
    )
    rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    existing_versions = {int(row["version"]) for row in rows}

    applied: list[int] = []
    for version, name, migrate_fn in MIGRATIONS:
        if version in existing_versions:
            continue
        with db.transaction() as tx:
            migrate_fn(tx)
            tx.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, _utc_now_iso()),
            )
        applied.append(version)
    return applied
