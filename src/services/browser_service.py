"""Domain orchestration service for workspaces, tabs, favorites, and side-apps."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from src.core.links_export import (
    serialize_all_links_json,
    serialize_favorites_html,
    serialize_favorites_json,
    serialize_side_apps_json,
)
from src.core.links_import import (
    ImportSummary,
    ImportedFavorite,
    canonicalize_import_url,
    parse_links_file,
)

from src.core.models import (
    ArchivedMission,
    Favorite,
    SideApp,
    SideAppViewMode,
    Tab,
    Workspace,
    WorkspaceKind,
)
from src.core.viewport import normalize_url_input
from src.database.paths import favicons_root_path
from src.repositories.browser_repository import BrowserRepository
from src.services.thumbnail_service import _atomic_write_bytes, _unlink_safe, encode_favicon

DEFAULT_PERSISTENT_ACCENTS = ("#00E5FF", "#A855F7", "#22C55E", "#38BDF8", "#F472B6")
DEFAULT_EPHEMERAL_ACCENT = "#FF4D2E"


def _atomic_write_text(target_path: Path, content: str) -> None:
    """Atomically write UTF-8 text (without BOM) using a sibling temp file and os.replace."""
    dest = Path(target_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".{dest.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp_path.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp_path, dest)
    except Exception:
        _unlink_safe(tmp_path)
        raise


@dataclass(slots=True)
class WorkspaceOverviewItem:
    """Overview projection of a workspace with its filtered tabs and favorites."""

    workspace: Workspace
    tabs: list[Tab]
    favorites: list[Favorite]


@dataclass(slots=True)
class OverviewFilterResult:
    """Filtered Overview Page projection across all 4 zones."""

    global_favorites: list[Favorite]
    persistent_workspaces: list[WorkspaceOverviewItem]
    ephemeral_workspaces: list[WorkspaceOverviewItem]


class BrowserService:
    """Coordinates Bowser workspace, tab, favorite, and side-app workflows."""

    def __init__(self, repo: BrowserRepository) -> None:
        self.repo = repo
        self._closed_tabs: list[tuple[int, str, str]] = []

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    def list_workspaces(self, kind: WorkspaceKind | None = None) -> list[Workspace]:
        return self.repo.list_workspaces(kind=kind)

    def get_workspace(self, workspace_id: int) -> Workspace | None:
        return self.repo.get_workspace(workspace_id)

    def create_persistent_workspace(
        self,
        name: str,
        accent_hex: str | None = None,
        starter_url: str = "about:blank",
    ) -> Workspace:
        existing = self.repo.list_workspaces("persistent")
        chosen_accent = accent_hex or DEFAULT_PERSISTENT_ACCENTS[
            len(existing) % len(DEFAULT_PERSISTENT_ACCENTS)
        ]
        profile_key = f"ws_{uuid.uuid4().hex[:10]}"
        ws = self.repo.create_workspace(
            name=name.strip() or f"Workspace {len(existing) + 1}",
            kind="persistent",
            accent_hex=chosen_accent,
            profile_key=profile_key,
        )
        self.repo.create_tab(
            workspace_id=ws.id,
            title=f"{ws.name} — New Tab",
            url=normalize_url_input(starter_url) if starter_url != "about:blank" else "about:blank",
            is_active=True,
        )
        return ws

    def create_ephemeral_workspace(
        self,
        name: str | None = None,
        starter_url: str = "about:blank",
    ) -> Workspace:
        existing_ephemeral = self.repo.list_workspaces("ephemeral")
        label = (name or "").strip() or f"Task #{len(existing_ephemeral) + 1}"
        profile_key = f"ephemeral_{uuid.uuid4().hex[:10]}"
        ws = self.repo.create_workspace(
            name=label,
            kind="ephemeral",
            accent_hex=DEFAULT_EPHEMERAL_ACCENT,
            profile_key=profile_key,
        )
        self.repo.create_tab(
            workspace_id=ws.id,
            title=f"{label} — Start",
            url=normalize_url_input(starter_url) if starter_url != "about:blank" else "about:blank",
            is_active=True,
        )
        return ws

    def set_workspace_hibernated(self, workspace_id: int, hibernated: bool) -> Workspace | None:
        return self.repo.update_workspace(workspace_id, is_hibernated=hibernated)

    def toggle_workspace_hibernated(self, workspace_id: int) -> Workspace | None:
        ws = self.repo.get_workspace(workspace_id)
        if ws is None:
            return None
        return self.repo.update_workspace(workspace_id, is_hibernated=not ws.is_hibernated)

    def promote_ephemeral_workspace(self, workspace_id: int) -> Workspace | None:
        """Promote an ephemeral workspace to persistent with a durable profile key."""
        ws = self.repo.get_workspace(workspace_id)
        if ws is None:
            return None
        if ws.kind == "persistent":
            return ws

        persistent_list = self.repo.list_workspaces("persistent")
        next_sort = (max((item.sort_order for item in persistent_list), default=-1)) + 1
        new_profile_key = f"ws_{ws.id}"
        accent = DEFAULT_PERSISTENT_ACCENTS[len(persistent_list) % len(DEFAULT_PERSISTENT_ACCENTS)]
        return self.repo.update_workspace(
            workspace_id,
            kind="persistent",
            profile_key=new_profile_key,
            accent_hex=accent,
            sort_order=next_sort,
        )

    def archive_ephemeral_workspace(self, workspace_id: int) -> ArchivedMission | None:
        """Snapshot an ephemeral workspace's tabs into archived_missions and delete it atomically."""
        ws = self.repo.get_workspace(workspace_id)
        if ws is None:
            return None

        tabs = self.repo.list_tabs(workspace_id)
        payload = json.dumps(
            [{"title": t.title, "url": t.url} for t in tabs],
            ensure_ascii=False,
        )
        archived_at = datetime.now(timezone.utc).isoformat()
        with self.repo.db.transaction() as tx:
            cur = tx.execute(
                """
                INSERT INTO archived_missions (name, tabs_json, archived_at)
                VALUES (?, ?, ?)
                """,
                (ws.name, payload, archived_at),
            )
            mission_id = int(cur.lastrowid)
            tx.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))

        self._closed_tabs = [item for item in self._closed_tabs if item[0] != workspace_id]
        row = self.repo.db.connection.execute(
            "SELECT * FROM archived_missions WHERE id = ?",
            (mission_id,),
        ).fetchone()
        if row is None:
            return None
        return ArchivedMission(
            id=int(row["id"]),
            name=str(row["name"]),
            tabs_json=str(row["tabs_json"]),
            archived_at=str(row["archived_at"]),
        )

    def list_archived_missions(self) -> list[ArchivedMission]:
        return self.repo.list_archived_missions()

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------

    def list_tabs(self, workspace_id: int) -> list[Tab]:
        return self.repo.list_tabs(workspace_id)

    def get_active_tab(self, workspace_id: int) -> Tab | None:
        tabs = self.repo.list_tabs(workspace_id)
        for tab in tabs:
            if tab.is_active:
                return tab
        if tabs:
            return self.repo.set_active_tab(workspace_id, tabs[0].id)
        return None

    def open_tab(
        self,
        workspace_id: int,
        url: str = "about:blank",
        title: str | None = None,
        *,
        activate: bool = True,
    ) -> Tab:
        ws = self.repo.get_workspace(workspace_id)
        if ws is not None and ws.is_hibernated:
            self.repo.update_workspace(workspace_id, is_hibernated=False)
        normalized = normalize_url_input(url) if url.strip() else "about:blank"
        effective_title = title or ("New Tab" if normalized == "about:blank" else normalized)
        return self.repo.create_tab(
            workspace_id=workspace_id,
            title=effective_title,
            url=normalized,
            is_active=activate,
        )

    def open_tab_adjacent(
        self,
        workspace_id: int,
        url: str,
        title: str | None = None,
        *,
        activate: bool = True,
    ) -> Tab:
        """Open a new tab immediately after the active tab in `workspace_id`."""
        ws = self.repo.get_workspace(workspace_id)
        if ws is not None and ws.is_hibernated:
            self.repo.update_workspace(workspace_id, is_hibernated=False)
        active = self.get_active_tab(workspace_id)
        normalized = normalize_url_input(url) if url.strip() else "about:blank"
        effective_title = title or ("New Tab" if normalized == "about:blank" else normalized)
        return self.repo.create_tab_after(
            workspace_id=workspace_id,
            after_tab_id=active.id if active is not None else None,
            title=effective_title,
            url=normalized,
            is_active=activate,
        )

    def duplicate_active_tab(
        self,
        workspace_id: int,
        live_url: str | None = None,
        live_title: str | None = None,
    ) -> Tab:
        """Duplicate the active tab right after it using `live_url` (or stored URL / about:blank)."""
        ws = self.repo.get_workspace(workspace_id)
        if ws is not None and ws.is_hibernated:
            self.repo.update_workspace(workspace_id, is_hibernated=False)

        active = self.get_active_tab(workspace_id)
        cleaned_live = (live_url or "").strip()
        if cleaned_live and cleaned_live.lower() != "about:blank":
            resolved = cleaned_live
        elif active is not None and (active.url or "").strip():
            resolved = active.url.strip()
        else:
            resolved = "about:blank"

        if not resolved or resolved.lower() == "about:blank":
            target_url = "about:blank"
            target_title = "New Tab"
        else:
            target_url = normalize_url_input(resolved)
            cleaned_title = (live_title or "").strip()
            fallback_title = (
                active.title if active is not None and active.title and active.url == target_url else ""
            )
            target_title = cleaned_title or fallback_title or target_url

        return self.repo.create_tab_after(
            workspace_id=workspace_id,
            after_tab_id=active.id if active is not None else None,
            title=target_title,
            url=target_url,
            is_active=True,
        )

    def activate_tab(self, workspace_id: int, tab_id: int) -> Tab | None:
        ws = self.repo.get_workspace(workspace_id)
        if ws is not None and ws.is_hibernated:
            self.repo.update_workspace(workspace_id, is_hibernated=False)
        return self.repo.set_active_tab(workspace_id, tab_id)

    def move_tab_to_workspace_at(
        self,
        tab_id: int,
        target_workspace_id: int,
        insert_index: int | None = None,
        *,
        activate: bool = True,
    ) -> Tab | None:
        """Relocate an existing tab to `target_workspace_id` at `insert_index` atomically."""
        ws = self.repo.get_workspace(target_workspace_id)
        if ws is not None and ws.is_hibernated:
            self.repo.update_workspace(target_workspace_id, is_hibernated=False)
        return self.repo.move_tab_to_workspace_at(
            tab_id,
            target_workspace_id,
            insert_index,
            activate=activate,
        )

    def close_tab(self, tab_id: int) -> Tab | None:
        """Close a tab, record it for Ctrl+Shift+T, and return the next active tab."""
        tab = self.repo.get_tab(tab_id)
        if tab is None:
            return None

        ws_id = tab.workspace_id
        siblings = self.repo.list_tabs(ws_id)
        if tab.url != "about:blank" or len(siblings) > 1:
            self._closed_tabs.append((ws_id, tab.title, tab.url))

        idx = next((i for i, item in enumerate(siblings) if item.id == tab_id), 0)
        self.repo.delete_tab(tab_id)

        remaining = self.repo.list_tabs(ws_id)
        if not remaining:
            return self.repo.create_tab(
                workspace_id=ws_id,
                title="New Tab",
                url="about:blank",
                is_active=True,
            )

        for item in remaining:
            if item.is_active:
                return item

        next_idx = min(idx, len(remaining) - 1)
        return self.repo.set_active_tab(ws_id, remaining[next_idx].id)

    def reopen_closed_tab(self, fallback_workspace_id: int | None = None) -> Tab | None:
        """Reopen the most recently closed tab if its workspace still exists."""
        while self._closed_tabs:
            ws_id, title, url = self._closed_tabs.pop()
            target_ws_id = ws_id if self.repo.get_workspace(ws_id) is not None else fallback_workspace_id
            if target_ws_id is None:
                continue
            return self.repo.create_tab(
                workspace_id=target_ws_id,
                title=title,
                url=url,
                is_active=True,
            )
        return None

    def cycle_tab(self, workspace_id: int, delta: int) -> Tab | None:
        """Cycle forward (+1) or backward (-1) among tabs in a workspace."""
        tabs = self.repo.list_tabs(workspace_id)
        if not tabs:
            return None
        active_idx = next((i for i, t in enumerate(tabs) if t.is_active), 0)
        next_idx = (active_idx + delta) % len(tabs)
        return self.repo.set_active_tab(workspace_id, tabs[next_idx].id)

    def jump_to_tab_index(self, workspace_id: int, one_based_index: int) -> Tab | None:
        """Jump to a 1-based tab position (9 always jumps to the last tab)."""
        tabs = self.repo.list_tabs(workspace_id)
        if not tabs or one_based_index < 1:
            return None
        if one_based_index == 9:
            target = tabs[-1]
        elif one_based_index <= len(tabs):
            target = tabs[one_based_index - 1]
        else:
            return None
        return self.repo.set_active_tab(workspace_id, target.id)

    def move_tab(
        self,
        tab_id: int,
        target_workspace_id: int,
        target_index: int | None = None,
    ) -> Tab | None:
        return self.repo.move_tab(tab_id, target_workspace_id, target_index)

    def update_tab_navigation(
        self,
        tab_id: int,
        *,
        url: str | None = None,
        title: str | None = None,
    ) -> Tab | None:
        return self.repo.update_tab(tab_id, url=url, title=title, touch_accessed=True)

    # ------------------------------------------------------------------
    # Favorites
    # ------------------------------------------------------------------

    @staticmethod
    def _canonical_favorite_url(url: str) -> str:
        raw = (url or "").strip()
        if not raw:
            return ""
        normalized = normalize_url_input(raw)
        parts = urlsplit(normalized)
        scheme = parts.scheme.lower()
        netloc = parts.netloc.lower()
        path = parts.path.rstrip("/")
        return urlunsplit((scheme, netloc, path, parts.query, parts.fragment))

    @staticmethod
    def _origin_of_url(url: str) -> str:
        parts = urlsplit((url or "").strip())
        if not parts.scheme or not parts.netloc:
            return ""
        return f"{parts.scheme.lower()}://{parts.netloc.lower()}"

    @staticmethod
    def _read_favicon_bytes(
        favicon_bytes: bytes | None,
        source_favicon_path: str | Path | None,
    ) -> bytes | None:
        if favicon_bytes:
            return favicon_bytes
        if source_favicon_path:
            src_path = Path(source_favicon_path)
            try:
                if src_path.is_file():
                    return src_path.read_bytes()
            except OSError:
                return None
        return None

    def list_global_favorites(self) -> list[Favorite]:
        return self.repo.list_favorites(workspace_id=None)

    def list_workspace_favorites(self, workspace_id: int) -> list[Favorite]:
        return self.repo.list_favorites(workspace_id=workspace_id)

    def list_all_favorites(self) -> list[Favorite]:
        return self.repo.list_all_favorites()

    def get_favorite(self, favorite_id: int) -> Favorite | None:
        return self.repo.get_favorite(favorite_id)

    def add_favorite(
        self,
        *,
        workspace_id: int | None,
        title: str,
        url: str,
        icon_emoji: str = "",
        favicon_path: str = "",
        favicon_bytes: bytes | None = None,
        source_favicon_path: str | Path | None = None,
        data_dir: Path | None = None,
    ) -> Favorite:
        created = self.repo.create_favorite(
            workspace_id=workspace_id,
            title=title,
            url=normalize_url_input(url),
            icon_emoji=icon_emoji,
            favicon_path=favicon_path,
        )
        raw_bytes = self._read_favicon_bytes(favicon_bytes, source_favicon_path)
        if raw_bytes:
            updated = self.update_favorite_favicon(created.id, raw_bytes, data_dir=data_dir)
            if updated is not None:
                return updated
        return created

    def pin_favorite(
        self,
        *,
        workspace_id: int | None,
        title: str,
        url: str,
        icon_emoji: str = "",
        favicon_bytes: bytes | None = None,
        source_favicon_path: str | Path | None = None,
        data_dir: Path | None = None,
    ) -> tuple[Favorite, bool]:
        """Pin a favorite into the target scope without duplicating by canonical URL.

        Returns `(favorite, created)` where `created` is `False` if already pinned.
        """
        canon_target = self._canonical_favorite_url(url)
        existing_list = self.repo.list_favorites(workspace_id=workspace_id)
        for existing in existing_list:
            if self._canonical_favorite_url(existing.url) == canon_target:
                has_icon = bool(existing.favicon_path) and Path(existing.favicon_path).is_file()
                if not has_icon:
                    raw_bytes = self._read_favicon_bytes(favicon_bytes, source_favicon_path)
                    if raw_bytes:
                        updated = self.update_favorite_favicon(
                            existing.id, raw_bytes, data_dir=data_dir
                        )
                        if updated is not None:
                            return updated, False
                return existing, False

        created = self.add_favorite(
            workspace_id=workspace_id,
            title=title,
            url=url,
            icon_emoji=icon_emoji,
            favicon_bytes=favicon_bytes,
            source_favicon_path=source_favicon_path,
            data_dir=data_dir,
        )
        return created, True

    def update_favorite_favicon(
        self,
        favorite_id: int,
        icon_bytes: bytes,
        *,
        data_dir: Path | None = None,
    ) -> Favorite | None:
        """Encode and persist a 32x32 PNG favicon at favicons/favorite_<id>.png."""
        if not icon_bytes:
            return None
        fav = self.repo.get_favorite(favorite_id)
        if fav is None:
            return None
        try:
            png_bytes = encode_favicon(icon_bytes)
        except (OSError, ValueError):
            return None
        target = favicons_root_path(self._resolve_data_dir(data_dir)) / f"favorite_{favorite_id}.png"
        _atomic_write_bytes(target, png_bytes)
        return self.repo.update_favorite_favicon_path(favorite_id, str(target))

    def toggle_favorite_scope(
        self,
        favorite_id: int,
        active_workspace_id: int,
    ) -> Favorite | None:
        """Toggle a favorite between Global (workspace_id=None) and `active_workspace_id`."""
        fav = self.repo.get_favorite(favorite_id)
        if fav is None:
            return None
        target_ws: int | None = None if fav.workspace_id is not None else active_workspace_id
        return self.repo.update_favorite_scope(favorite_id, target_ws)

    def refresh_favorite_favicons_for_url(
        self,
        url: str,
        icon_bytes: bytes,
        *,
        data_dir: Path | None = None,
    ) -> int:
        """Refresh saved favorite favicons matching `url` (or same-origin root favorites)."""
        if not icon_bytes or not (url or "").strip():
            return 0
        canon_page = self._canonical_favorite_url(url)
        page_origin = self._origin_of_url(canon_page)
        if not canon_page:
            return 0

        try:
            png_bytes = encode_favicon(icon_bytes)
        except (OSError, ValueError):
            return 0

        fav_dir = favicons_root_path(self._resolve_data_dir(data_dir))
        updated_count = 0
        for fav in self.repo.list_all_favorites():
            canon_fav = self._canonical_favorite_url(fav.url)
            exact_match = canon_fav == canon_page
            parts = urlsplit(canon_fav)
            is_root_fav = parts.path in ("", "/") and not parts.query
            same_origin_root = bool(page_origin) and is_root_fav and self._origin_of_url(canon_fav) == page_origin
            has_file = bool(fav.favicon_path) and Path(fav.favicon_path).is_file()
            if exact_match or (same_origin_root and not has_file):
                target = fav_dir / f"favorite_{fav.id}.png"
                _atomic_write_bytes(target, png_bytes)
                self.repo.update_favorite_favicon_path(fav.id, str(target))
                updated_count += 1
        return updated_count

    def remove_favorite(self, favorite_id: int, *, data_dir: Path | None = None) -> bool:
        fav = self.repo.get_favorite(favorite_id)
        removed = self.repo.delete_favorite(favorite_id)
        if fav is not None and fav.favicon_path:
            _unlink_safe(Path(fav.favicon_path))
        _unlink_safe(
            favicons_root_path(self._resolve_data_dir(data_dir)) / f"favorite_{favorite_id}.png"
        )
        return removed

    # ------------------------------------------------------------------
    # Side-Apps
    # ------------------------------------------------------------------

    def list_side_apps(self) -> list[SideApp]:
        return self.repo.list_side_apps()

    def get_side_app(self, side_app_id: int) -> SideApp | None:
        return self.repo.get_side_app(side_app_id)

    def _resolve_data_dir(self, data_dir: Path | None) -> Path:
        return (data_dir or self.repo.db.db_path.parent).resolve()

    def add_side_app(
        self,
        *,
        title: str,
        url: str,
        icon_emoji: str = "",
        view_mode: SideAppViewMode = "mobile",
        favicon_path: str = "",
    ) -> SideApp:
        return self.repo.create_side_app(
            title=title.strip() or "Side App",
            url=normalize_url_input(url),
            icon_emoji=icon_emoji,
            view_mode=view_mode,
            favicon_path=favicon_path,
        )

    def pin_side_app(
        self,
        *,
        title: str,
        url: str,
        icon_emoji: str = "",
        view_mode: SideAppViewMode = "mobile",
        favicon_bytes: bytes | None = None,
        source_favicon_path: str | Path | None = None,
        data_dir: Path | None = None,
    ) -> SideApp:
        """Create a pinned Side-App and save a dedicated 32x32 PNG favicon copy if available."""
        created = self.add_side_app(
            title=title,
            url=url,
            icon_emoji=icon_emoji,
            view_mode=view_mode,
            favicon_path="",
        )
        raw_bytes = favicon_bytes
        if not raw_bytes and source_favicon_path:
            src_path = Path(source_favicon_path)
            try:
                if src_path.is_file():
                    raw_bytes = src_path.read_bytes()
            except OSError:
                raw_bytes = None
        if raw_bytes:
            updated = self.update_side_app_favicon(created.id, raw_bytes, data_dir=data_dir)
            if updated is not None:
                return updated
        return created

    def update_side_app_favicon(
        self,
        side_app_id: int,
        icon_bytes: bytes,
        *,
        data_dir: Path | None = None,
    ) -> SideApp | None:
        """Encode and persist a 32x32 PNG favicon for a Side-App at favicons/side_app_<id>.png."""
        if not icon_bytes:
            return None
        app = self.repo.get_side_app(side_app_id)
        if app is None:
            return None
        try:
            png_bytes = encode_favicon(icon_bytes)
        except (OSError, ValueError):
            return None

        target = favicons_root_path(self._resolve_data_dir(data_dir)) / f"side_app_{side_app_id}.png"
        _atomic_write_bytes(target, png_bytes)
        return self.repo.update_side_app_favicon_path(side_app_id, str(target))

    def set_side_app_view_mode(
        self,
        side_app_id: int,
        view_mode: SideAppViewMode,
    ) -> SideApp | None:
        return self.repo.update_side_app_view_mode(side_app_id, view_mode)

    def toggle_side_app_view_mode(self, side_app_id: int) -> SideApp | None:
        app = self.repo.get_side_app(side_app_id)
        if app is None:
            return None
        next_mode: SideAppViewMode = "desktop" if app.view_mode == "mobile" else "mobile"
        return self.repo.update_side_app_view_mode(side_app_id, next_mode)

    def delete_side_app(self, side_app_id: int, *, data_dir: Path | None = None) -> SideApp | None:
        """Delete a Side-App row and unlink its cached favicon PNG, returning the deleted record."""
        app = self.repo.get_side_app(side_app_id)
        removed = self.repo.delete_side_app(side_app_id)
        if app is not None and app.favicon_path:
            _unlink_safe(Path(app.favicon_path))
        _unlink_safe(
            favicons_root_path(self._resolve_data_dir(data_dir)) / f"side_app_{side_app_id}.png"
        )
        return app if removed else None

    def remove_side_app(self, side_app_id: int, *, data_dir: Path | None = None) -> bool:
        return self.delete_side_app(side_app_id, data_dir=data_dir) is not None

    # ------------------------------------------------------------------
    # Portable Exports (JSON & Netscape HTML)
    # ------------------------------------------------------------------

    def _workspace_names_map(self) -> dict[int, str]:
        return {ws.id: ws.name for ws in self.repo.list_workspaces()}

    def export_side_apps_json(self, target_path: Path) -> int:
        apps = self.repo.list_side_apps()
        content = serialize_side_apps_json(apps)
        _atomic_write_text(target_path, content)
        return len(apps)

    def export_favorites_json(self, target_path: Path) -> int:
        favorites = self.repo.list_all_favorites()
        content = serialize_favorites_json(favorites, self._workspace_names_map())
        _atomic_write_text(target_path, content)
        return len(favorites)

    def export_favorites_html(self, target_path: Path) -> int:
        favorites = self.repo.list_all_favorites()
        content = serialize_favorites_html(favorites, self._workspace_names_map())
        _atomic_write_text(target_path, content)
        return len(favorites)

    def export_all_links_json(self, target_path: Path) -> tuple[int, int]:
        apps = self.repo.list_side_apps()
        favorites = self.repo.list_all_favorites()
        content = serialize_all_links_json(apps, favorites, self._workspace_names_map())
        _atomic_write_text(target_path, content)
        return len(apps), len(favorites)

    def import_links_from_file(
        self,
        source_path: Path,
        favorite_target: str = "auto",
        active_workspace_id: int | None = None,
    ) -> ImportSummary:
        """Read-only parse and atomically import Right Sidebar websites and Favorites."""
        target_mode = (favorite_target or "auto").strip().lower()
        if target_mode not in ("auto", "global", "active_workspace"):
            raise ValueError(f"Unsupported favorite import target: {favorite_target!r}")

        src = Path(source_path)
        raw_text = src.read_text(encoding="utf-8", errors="replace")
        bundle = parse_links_file(raw_text, filename_hint=src.name)

        persistent_workspaces = self.repo.list_workspaces(kind="persistent")
        persistent_by_name = {ws.name.casefold(): ws.id for ws in persistent_workspaces}
        persistent_ids = {ws.id for ws in persistent_workspaces}

        def _resolve_target_ws_id(fav: ImportedFavorite) -> int | None:
            if target_mode == "global":
                return None
            if target_mode == "active_workspace":
                if active_workspace_id is not None and active_workspace_id in persistent_ids:
                    return active_workspace_id
                return None
            # "auto"
            if fav.scope == "global" or not fav.workspace_name:
                return None
            return persistent_by_name.get(fav.workspace_name.casefold(), None)

        imported_side_apps = 0
        skipped_side_apps = 0
        imported_favorites = 0
        skipped_favorites = 0

        with self.repo.db.transaction() as tx:
            existing_side_rows = tx.execute(
                "SELECT url, sort_order FROM side_apps"
            ).fetchall()
            seen_side_urls: set[str] = set()
            next_side_order = 0
            for row in existing_side_rows:
                canon = canonicalize_import_url(str(row["url"]))
                if canon:
                    seen_side_urls.add(canon)
                next_side_order = max(next_side_order, int(row["sort_order"]) + 1)

            for app in bundle.side_apps:
                canon = canonicalize_import_url(app.url)
                if not canon or canon in seen_side_urls:
                    skipped_side_apps += 1
                    continue
                icon_emoji = "" if app.icon_emoji == "📌" else app.icon_emoji
                tx.execute(
                    """
                    INSERT INTO side_apps (title, url, icon_emoji, view_mode, sort_order, favicon_path)
                    VALUES (?, ?, ?, ?, ?, '')
                    """,
                    (app.title, app.url, icon_emoji, app.view_mode, next_side_order),
                )
                seen_side_urls.add(canon)
                next_side_order += 1
                imported_side_apps += 1

            existing_fav_rows = tx.execute(
                "SELECT workspace_id, url, sort_order FROM favorites"
            ).fetchall()
            seen_fav_keys: set[tuple[int | None, str]] = set()
            next_fav_orders: dict[int | None, int] = {}
            for row in existing_fav_rows:
                ws_id = int(row["workspace_id"]) if row["workspace_id"] is not None else None
                canon = canonicalize_import_url(str(row["url"]))
                if canon:
                    seen_fav_keys.add((ws_id, canon))
                next_fav_orders[ws_id] = max(
                    next_fav_orders.get(ws_id, 0),
                    int(row["sort_order"]) + 1,
                )

            for fav in bundle.favorites:
                dest_ws_id = _resolve_target_ws_id(fav)
                canon = canonicalize_import_url(fav.url)
                key = (dest_ws_id, canon)
                if not canon or key in seen_fav_keys:
                    skipped_favorites += 1
                    continue
                icon_emoji = "" if fav.icon_emoji == "📌" else fav.icon_emoji
                sort_order = next_fav_orders.get(dest_ws_id, 0)
                tx.execute(
                    """
                    INSERT INTO favorites (workspace_id, title, url, icon_emoji, sort_order, favicon_path)
                    VALUES (?, ?, ?, ?, ?, '')
                    """,
                    (dest_ws_id, fav.title, fav.url, icon_emoji, sort_order),
                )
                seen_fav_keys.add(key)
                next_fav_orders[dest_ws_id] = sort_order + 1
                imported_favorites += 1

        return ImportSummary(
            imported_side_apps=imported_side_apps,
            skipped_side_apps=skipped_side_apps,
            imported_favorites=imported_favorites,
            skipped_favorites=skipped_favorites,
            skipped_invalid=bundle.skipped_invalid,
            detected_format=bundle.detected_format,
        )

    # ------------------------------------------------------------------
    # Overview Filtering
    # ------------------------------------------------------------------

    def filter_overview(self, query: str = "") -> OverviewFilterResult:
        """Build a filtered projection of Global Favorites, Persistent Columns, and Ephemeral Shelf."""
        q = query.strip().lower()

        global_favs = self.list_global_favorites()
        if q:
            global_favs = [
                f for f in global_favs if q in f.title.lower() or q in f.url.lower()
            ]

        all_workspaces = self.list_workspaces()
        all_tabs_by_ws: dict[int, list[Tab]] = {}
        for tab in self.repo.list_all_tabs():
            all_tabs_by_ws.setdefault(tab.workspace_id, []).append(tab)

        all_favs_by_ws: dict[int, list[Favorite]] = {}
        for fav in self.repo.list_all_favorites():
            if fav.workspace_id is not None:
                all_favs_by_ws.setdefault(fav.workspace_id, []).append(fav)

        persistent_items: list[WorkspaceOverviewItem] = []
        ephemeral_items: list[WorkspaceOverviewItem] = []

        for ws in all_workspaces:
            ws_tabs = all_tabs_by_ws.get(ws.id, [])
            ws_favs = all_favs_by_ws.get(ws.id, [])

            if q:
                ws_name_match = q in ws.name.lower()
                matched_tabs = [
                    t for t in ws_tabs if ws_name_match or q in t.title.lower() or q in t.url.lower()
                ]
                matched_favs = [
                    f for f in ws_favs if ws_name_match or q in f.title.lower() or q in f.url.lower()
                ]
                if not ws_name_match and not matched_tabs and not matched_favs:
                    continue
                item = WorkspaceOverviewItem(
                    workspace=ws,
                    tabs=matched_tabs if not ws_name_match else ws_tabs,
                    favorites=matched_favs if not ws_name_match else ws_favs,
                )
            else:
                item = WorkspaceOverviewItem(workspace=ws, tabs=ws_tabs, favorites=ws_favs)

            if ws.kind == "persistent":
                persistent_items.append(item)
            else:
                ephemeral_items.append(item)

        return OverviewFilterResult(
            global_favorites=global_favs,
            persistent_workspaces=persistent_items,
            ephemeral_workspaces=ephemeral_items,
        )
