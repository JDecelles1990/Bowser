"""Pure-Python portable JSON and Netscape HTML exporters for Bowser websites (zero Qt/SQLite)."""

from __future__ import annotations

import html
import json
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone

from src.core.models import Favorite, SideApp

SCHEMA_VERSION = 1
APP_IDENTIFIER = "Bowser"


def _now_utc_iso(exported_at_utc: str | None = None) -> str:
    if exported_at_utc and exported_at_utc.strip():
        return exported_at_utc.strip()
    return datetime.now(timezone.utc).isoformat()


def _side_app_entry(app: SideApp) -> dict[str, object]:
    return {
        "title": app.title,
        "url": app.url,
        "view_mode": app.view_mode,
        "icon_emoji": app.icon_emoji,
        "sort_order": int(app.sort_order),
    }


def _favorite_entry(
    fav: Favorite,
    workspace_names_by_id: Mapping[int, str],
) -> dict[str, object]:
    if fav.workspace_id is None:
        scope = "global"
        workspace_name: str | None = None
    else:
        scope = "workspace"
        workspace_name = workspace_names_by_id.get(
            fav.workspace_id,
            f"Workspace {fav.workspace_id}",
        )
    return {
        "title": fav.title,
        "url": fav.url,
        "scope": scope,
        "workspace_name": workspace_name,
        "icon_emoji": fav.icon_emoji,
        "sort_order": int(fav.sort_order),
    }


def serialize_side_apps_json(
    side_apps: Iterable[SideApp],
    *,
    exported_at_utc: str | None = None,
) -> str:
    """Serialize Right Sidebar websites into portable Bowser JSON (omits local favicon_path)."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "app": APP_IDENTIFIER,
        "exported_at_utc": _now_utc_iso(exported_at_utc),
        "side_apps": [_side_app_entry(app) for app in side_apps],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def serialize_favorites_json(
    favorites: Iterable[Favorite],
    workspace_names_by_id: Mapping[int, str],
    *,
    exported_at_utc: str | None = None,
) -> str:
    """Serialize Global and Workspace favorites into portable Bowser JSON."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "app": APP_IDENTIFIER,
        "exported_at_utc": _now_utc_iso(exported_at_utc),
        "favorites": [_favorite_entry(fav, workspace_names_by_id) for fav in favorites],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def serialize_all_links_json(
    side_apps: Iterable[SideApp],
    favorites: Iterable[Favorite],
    workspace_names_by_id: Mapping[int, str],
    *,
    exported_at_utc: str | None = None,
) -> str:
    """Serialize both Right Sidebar websites and Favorites into a combined portable backup JSON."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "app": APP_IDENTIFIER,
        "exported_at_utc": _now_utc_iso(exported_at_utc),
        "side_apps": [_side_app_entry(app) for app in side_apps],
        "favorites": [_favorite_entry(fav, workspace_names_by_id) for fav in favorites],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def serialize_favorites_html(
    favorites: Iterable[Favorite],
    workspace_names_by_id: Mapping[int, str],
    *,
    exported_at_utc: str | None = None,
) -> str:
    """Serialize favorites into a valid UTF-8 Netscape Bookmark File with strict HTML escaping."""
    global_favs: list[Favorite] = []
    ws_groups: dict[int, list[Favorite]] = {}
    for fav in favorites:
        if fav.workspace_id is None:
            global_favs.append(fav)
        else:
            ws_groups.setdefault(fav.workspace_id, []).append(fav)

    _ = _now_utc_iso(exported_at_utc)
    lines: list[str] = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        "<!-- Exported by Bowser -->",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        "<TITLE>Bowser Favorites</TITLE>",
        "<H1>Bowser Favorites</H1>",
        "<DL><p>",
    ]

    def _emit_folder(folder_name: str, items: list[Favorite]) -> None:
        esc_folder = html.escape(folder_name, quote=True)
        lines.append(f"    <DT><H3>{esc_folder}</H3>")
        lines.append("    <DL><p>")
        for fav in items:
            esc_url = html.escape(fav.url, quote=True)
            esc_title = html.escape(fav.title or fav.url, quote=True)
            lines.append(f'        <DT><A HREF="{esc_url}">{esc_title}</A>')
        lines.append("    </DL><p>")

    if global_favs:
        _emit_folder("Global Favorites", global_favs)

    for ws_id in sorted(ws_groups.keys()):
        folder_name = workspace_names_by_id.get(ws_id, f"Workspace {ws_id}")
        _emit_folder(folder_name, ws_groups[ws_id])

    lines.append("</DL><p>")
    return "\n".join(lines) + "\n"
