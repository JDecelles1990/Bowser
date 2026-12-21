"""Pure-Python domain models for Bowser."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

WorkspaceKind = Literal["persistent", "ephemeral"]
SideAppViewMode = Literal["mobile", "desktop"]
ShieldRuleKind = Literal["shield", "oauth_allowlist"]
MemoryMatchSource = Literal["fts5", "vector", "hybrid"]
DownloadState = Literal[
    "requested",
    "in_progress",
    "paused",
    "completed",
    "cancelled",
    "interrupted",
]


@dataclass(slots=True)
class Workspace:
    """Represents a persistent or ephemeral browser workspace."""

    id: int
    name: str
    kind: WorkspaceKind
    accent_hex: str
    profile_key: str
    is_hibernated: bool
    sort_order: int
    created_at: str


@dataclass(slots=True)
class Tab:
    """Represents a browser tab belonging to a workspace."""

    id: int
    workspace_id: int
    title: str
    url: str
    thumbnail_path: str | None
    is_active: bool
    sort_order: int
    last_accessed_at: str
    favicon_path: str = ""


@dataclass(slots=True)
class Favorite:
    """Represents a global (workspace_id is None) or workspace-pinned favorite."""

    id: int
    workspace_id: int | None
    title: str
    url: str
    icon_emoji: str
    sort_order: int
    favicon_path: str = ""


@dataclass(slots=True)
class SideApp:
    """Represents a pinned Right-Side App with persisted mobile/desktop mode."""

    id: int
    title: str
    url: str
    icon_emoji: str
    view_mode: SideAppViewMode
    sort_order: int
    favicon_path: str = ""


@dataclass(slots=True)
class ArchivedMission:
    """Snapshot of an archived ephemeral task workspace."""

    id: int
    name: str
    tabs_json: str
    archived_at: str


@dataclass(slots=True)
class ShieldRule:
    """Represents a persisted Read-Only Shield domain or OAuth allowlist rule."""

    id: int
    domain_pattern: str
    rule_kind: ShieldRuleKind
    path_prefix: str
    enabled: bool
    created_at: str


@dataclass(slots=True)
class WebMemoryEntry:
    """Represents an indexed page snapshot stored in Web Memory."""

    id: int
    url: str
    domain: str
    workspace_id: int | None
    title: str
    content_text: str
    content_sha256: str
    has_embedding: bool
    captured_at: str
    updated_at: str


@dataclass(slots=True)
class WebMemoryHit:
    """Ranked search hit hydrated for Web Memory Drawer and Overview search."""

    entry_id: int
    url: str
    domain: str
    workspace_id: int | None
    workspace_name: str
    workspace_accent: str
    title: str
    snippet_html: str
    score: float
    match_source: MemoryMatchSource
    captured_at: str
    updated_at: str


@dataclass(slots=True)
class MemoryExclusion:
    """Domain pattern excluded from automatic Web Memory capture."""

    id: int
    domain_pattern: str
    reason: str


@dataclass(slots=True)
class RedactionRule:
    """Configurable pattern rule for sanitized evidence blur redaction."""

    id: int
    name: str
    pattern: str
    is_regex: bool
    enabled: bool
    created_at: str


@dataclass(slots=True)
class CaptureArtifact:
    """In-memory and persisted representation of a sanitized 85% JPEG capture."""

    jpeg_bytes: bytes
    width: int
    height: int
    url: str
    title: str
    domain: str
    workspace_name: str
    captured_at_local: str
    captured_at_utc: str
    redacted: bool
    saved_path: str | None = None
    handoff_jpg_path: str | None = None
    handoff_json_path: str | None = None


@dataclass(slots=True)
class DownloadRecord:
    """Represents an active or historical browser file download."""

    id: int
    filename: str
    url: str
    file_path: str
    mime_type: str
    total_bytes: int
    received_bytes: int
    state: DownloadState
    workspace_id: int | None
    started_at: str
    finished_at: str | None = None
    is_ephemeral: bool = False
    speed_bytes_per_sec: float = 0.0
