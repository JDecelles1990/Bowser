"""Domain orchestration service for workspaces, tabs, favorites, and side-apps."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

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
from src.repositories.browser_repository import BrowserRepository

DEFAULT_PERSISTENT_ACCENTS = ("#00E5FF", "#A855F7", "#22C55E", "#38BDF8", "#F472B6")
DEFAULT_EPHEMERAL_ACCENT = "#FF4D2E"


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

    def activate_tab(self, workspace_id: int, tab_id: int) -> Tab | None:
        ws = self.repo.get_workspace(workspace_id)
        if ws is not None and ws.is_hibernated:
            self.repo.update_workspace(workspace_id, is_hibernated=False)
        return self.repo.set_active_tab(workspace_id, tab_id)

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
        """Jump to a 1-based tab position (9 jumps to the last tab if fewer than 9)."""
        tabs = self.repo.list_tabs(workspace_id)
        if not tabs or one_based_index < 1:
            return None
        if one_based_index == 9 and len(tabs) < 9:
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

    def list_global_favorites(self) -> list[Favorite]:
        return self.repo.list_favorites(workspace_id=None)

    def list_workspace_favorites(self, workspace_id: int) -> list[Favorite]:
        return self.repo.list_favorites(workspace_id=workspace_id)

    def add_favorite(
        self,
        *,
        workspace_id: int | None,
        title: str,
        url: str,
        icon_emoji: str = "⭐",
    ) -> Favorite:
        return self.repo.create_favorite(
            workspace_id=workspace_id,
            title=title,
            url=normalize_url_input(url),
            icon_emoji=icon_emoji,
        )

    def remove_favorite(self, favorite_id: int) -> bool:
        return self.repo.delete_favorite(favorite_id)

    # ------------------------------------------------------------------
    # Side-Apps
    # ------------------------------------------------------------------

    def list_side_apps(self) -> list[SideApp]:
        return self.repo.list_side_apps()

    def get_side_app(self, side_app_id: int) -> SideApp | None:
        return self.repo.get_side_app(side_app_id)

    def add_side_app(
        self,
        *,
        title: str,
        url: str,
        icon_emoji: str = "🌐",
        view_mode: SideAppViewMode = "mobile",
    ) -> SideApp:
        return self.repo.create_side_app(
            title=title.strip() or "Side App",
            url=normalize_url_input(url),
            icon_emoji=icon_emoji,
            view_mode=view_mode,
        )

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

    def remove_side_app(self, side_app_id: int) -> bool:
        return self.repo.delete_side_app(side_app_id)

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
