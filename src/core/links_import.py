"""Pure-Python portable link import parsers for Bowser JSON, Chromium Bookmarks, and Netscape HTML."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_PIN_EMOJI = "📌"
_NETSCAPE_SIGNATURE_RE = re.compile(
    r"<!doctype\s+netscape-bookmark-file-1|<dl\b|<a\b[^>]*\bhref\s*=",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ImportedSideApp:
    """Validated Right Sidebar website parsed from a portable backup file."""

    title: str
    url: str
    view_mode: str = "mobile"
    icon_emoji: str = ""
    sort_order: int | None = None


@dataclass(frozen=True, slots=True)
class ImportedFavorite:
    """Validated favorite website parsed from a portable backup or bookmark file."""

    title: str
    url: str
    scope: str = "global"
    workspace_name: str | None = None
    icon_emoji: str = ""
    sort_order: int | None = None


@dataclass(frozen=True, slots=True)
class ParsedLinksBundle:
    """Parsed links payload returned by any Bowser import parser."""

    side_apps: tuple[ImportedSideApp, ...] = ()
    favorites: tuple[ImportedFavorite, ...] = ()
    skipped_invalid: int = 0
    detected_format: str = ""


@dataclass(frozen=True, slots=True)
class ImportSummary:
    """Result counts returned after an atomic link import."""

    imported_side_apps: int
    skipped_side_apps: int
    imported_favorites: int
    skipped_favorites: int
    skipped_invalid: int
    detected_format: str


def canonicalize_import_url(raw_url: str) -> str:
    """Validate and canonicalize an HTTP(S) URL for comparison/deduplication.

    Returns an empty string when the URL is empty, malformed, lacks a hostname,
    or uses a non-HTTP(S) scheme (`javascript:`, `file:`, `chrome:`, `edge:`, etc.).
    """
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        hostname = parts.hostname
    except ValueError:
        return ""
    if scheme not in _ALLOWED_SCHEMES or not hostname:
        return ""
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/")
    return urlunsplit((scheme, netloc, path, parts.query, parts.fragment))


def _clean_http_url(raw_url: str) -> str:
    """Validate and return a clean HTTP(S) URL preserving non-trailing path, or '' if invalid."""
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        hostname = parts.hostname
    except ValueError:
        return ""
    if scheme not in _ALLOWED_SCHEMES or not hostname:
        return ""
    return urlunsplit((scheme, parts.netloc.lower(), parts.path, parts.query, parts.fragment))


def _sanitize_view_mode(raw: object) -> str:
    if isinstance(raw, str):
        lowered = raw.strip().lower()
        if lowered in ("mobile", "desktop"):
            return lowered
    return "mobile"


def _sanitize_emoji(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = raw.strip()
    if cleaned == _PIN_EMOJI:
        return ""
    return cleaned


def _coerce_sort_order(raw: object) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped.isdigit():
            return int(stripped)
    return None


def _coerce_title(raw: object, fallback_url: str) -> str:
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return fallback_url


def _normalize_scope_and_workspace(
    raw_scope: object,
    raw_workspace_name: object,
) -> tuple[str, str | None]:
    ws_name = raw_workspace_name.strip() if isinstance(raw_workspace_name, str) else ""
    scope_str = raw_scope.strip().lower() if isinstance(raw_scope, str) else ""

    if scope_str == "global":
        return "global", None
    if ws_name and ws_name.casefold() == "global favorites":
        return "global", None
    if ws_name:
        return "workspace", ws_name
    return "global", None


def parse_bowser_json(raw_text: str) -> ParsedLinksBundle:
    """Parse any of the three Bowser portable JSON schemas (side_apps, favorites, or both)."""
    try:
        data = json.loads(raw_text.lstrip("\ufeff"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON file: {exc.msg}") from exc

    if not isinstance(data, dict):
        raise ValueError("Unsupported JSON format: expected a JSON object.")

    has_side_apps = "side_apps" in data
    has_favorites = "favorites" in data
    if not has_side_apps and not has_favorites:
        raise ValueError(
            "Unsupported Bowser JSON backup: missing 'side_apps' and 'favorites' lists."
        )

    raw_side_apps = data.get("side_apps")
    raw_favorites = data.get("favorites")
    if has_side_apps and not isinstance(raw_side_apps, list):
        raise ValueError("Invalid Bowser JSON backup: 'side_apps' must be a list.")
    if has_favorites and not isinstance(raw_favorites, list):
        raise ValueError("Invalid Bowser JSON backup: 'favorites' must be a list.")

    side_apps: list[ImportedSideApp] = []
    favorites: list[ImportedFavorite] = []
    skipped_invalid = 0

    if isinstance(raw_side_apps, list):
        for entry in raw_side_apps:
            if not isinstance(entry, dict):
                skipped_invalid += 1
                continue
            url = _clean_http_url(str(entry.get("url") or ""))
            if not url:
                skipped_invalid += 1
                continue
            side_apps.append(
                ImportedSideApp(
                    title=_coerce_title(entry.get("title"), url),
                    url=url,
                    view_mode=_sanitize_view_mode(entry.get("view_mode")),
                    icon_emoji=_sanitize_emoji(entry.get("icon_emoji")),
                    sort_order=_coerce_sort_order(entry.get("sort_order")),
                )
            )

    if isinstance(raw_favorites, list):
        for entry in raw_favorites:
            if not isinstance(entry, dict):
                skipped_invalid += 1
                continue
            url = _clean_http_url(str(entry.get("url") or ""))
            if not url:
                skipped_invalid += 1
                continue
            scope, ws_name = _normalize_scope_and_workspace(
                entry.get("scope"),
                entry.get("workspace_name"),
            )
            favorites.append(
                ImportedFavorite(
                    title=_coerce_title(entry.get("title"), url),
                    url=url,
                    scope=scope,
                    workspace_name=ws_name,
                    icon_emoji=_sanitize_emoji(entry.get("icon_emoji")),
                    sort_order=_coerce_sort_order(entry.get("sort_order")),
                )
            )

    if has_side_apps and has_favorites:
        detected_format = "bowser_all_links_json"
    elif has_side_apps:
        detected_format = "bowser_side_apps_json"
    else:
        detected_format = "bowser_favorites_json"

    return ParsedLinksBundle(
        side_apps=tuple(side_apps),
        favorites=tuple(favorites),
        skipped_invalid=skipped_invalid,
        detected_format=detected_format,
    )


def parse_chromium_bookmarks_json(raw_text: str) -> ParsedLinksBundle:
    """Parse Edge/Chrome Chromium `Bookmarks` JSON files into ImportedFavorite items."""
    try:
        data = json.loads(raw_text.lstrip("\ufeff"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid Chromium Bookmarks JSON: {exc.msg}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("roots"), dict):
        raise ValueError("Unsupported Chromium Bookmarks JSON: missing 'roots' object.")

    roots = data["roots"]
    favorites: list[ImportedFavorite] = []
    skipped_invalid = 0

    def _walk(node: object, top_folder_name: str | None, depth: int) -> None:
        nonlocal skipped_invalid
        if not isinstance(node, dict):
            return
        node_type = str(node.get("type") or "").strip().lower()
        if node_type == "url":
            url = _clean_http_url(str(node.get("url") or ""))
            if not url:
                skipped_invalid += 1
                return
            scope, ws_name = _normalize_scope_and_workspace(None, top_folder_name)
            favorites.append(
                ImportedFavorite(
                    title=_coerce_title(node.get("name"), url),
                    url=url,
                    scope=scope,
                    workspace_name=ws_name,
                    icon_emoji="",
                    sort_order=None,
                )
            )
            return

        if node_type == "folder":
            folder_name = node.get("name")
            next_top = top_folder_name
            if depth == 1 and isinstance(folder_name, str) and folder_name.strip():
                next_top = folder_name.strip()
            children = node.get("children")
            if isinstance(children, list):
                for child in children:
                    _walk(child, next_top, depth + 1)

    ordered_keys = [k for k in ("bookmark_bar", "other", "synced") if k in roots]
    for extra_key in sorted(roots.keys()):
        if extra_key not in ordered_keys:
            ordered_keys.append(extra_key)

    for key in ordered_keys:
        root_node = roots.get(key)
        if isinstance(root_node, dict):
            children = root_node.get("children")
            if isinstance(children, list):
                for child in children:
                    _walk(child, None, 1)

    return ParsedLinksBundle(
        side_apps=(),
        favorites=tuple(favorites),
        skipped_invalid=skipped_invalid,
        detected_format="chromium_bookmarks_json",
    )


class _NetscapeBookmarkParser(HTMLParser):
    """Stdlib HTMLParser extracting <A HREF> links and enclosing <H3> folder names."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.folder_stack: list[str] = []
        self._pending_folder: str | None = None
        self._in_h3: bool = False
        self._h3_chunks: list[str] = []
        self._in_a: bool = False
        self._a_href: str = ""
        self._a_chunks: list[str] = []
        self.entries: list[tuple[str, str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered == "dl":
            self.folder_stack.append(self._pending_folder or "")
            self._pending_folder = None
        elif lowered == "h3":
            self._in_h3 = True
            self._h3_chunks = []
        elif lowered == "a":
            href = ""
            for key, value in attrs:
                if key.lower() == "href" and value is not None:
                    href = value
                    break
            self._in_a = True
            self._a_href = href
            self._a_chunks = []

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered == "h3" and self._in_h3:
            self._in_h3 = False
            name = " ".join("".join(self._h3_chunks).split())
            self._pending_folder = name
            self._h3_chunks = []
        elif lowered == "a" and self._in_a:
            self._in_a = False
            title = " ".join("".join(self._a_chunks).split())
            folder_name = self._current_folder_name()
            self.entries.append((self._a_href, title, folder_name))
            self._a_href = ""
            self._a_chunks = []
        elif lowered == "dl" and self.folder_stack:
            self.folder_stack.pop()
            self._pending_folder = None

    def handle_data(self, data: str) -> None:
        if self._in_h3:
            self._h3_chunks.append(data)
        elif self._in_a:
            self._a_chunks.append(data)

    def _current_folder_name(self) -> str | None:
        for name in reversed(self.folder_stack):
            if name:
                return name
        return None


def parse_netscape_bookmarks_html(raw_text: str) -> ParsedLinksBundle:
    """Parse a Netscape Bookmark HTML file into ImportedFavorite items."""
    text = raw_text.lstrip("\ufeff")
    if not _NETSCAPE_SIGNATURE_RE.search(text):
        raise ValueError(
            "Unsupported HTML file: expected a Netscape Bookmark export (<DL> / <A HREF>)."
        )

    parser = _NetscapeBookmarkParser()
    parser.feed(text)
    parser.close()

    favorites: list[ImportedFavorite] = []
    skipped_invalid = 0

    for raw_href, raw_title, folder_name in parser.entries:
        url = _clean_http_url(raw_href)
        if not url:
            skipped_invalid += 1
            continue
        scope, ws_name = _normalize_scope_and_workspace(None, folder_name)
        favorites.append(
            ImportedFavorite(
                title=_coerce_title(raw_title, url),
                url=url,
                scope=scope,
                workspace_name=ws_name,
                icon_emoji="",
                sort_order=None,
            )
        )

    return ParsedLinksBundle(
        side_apps=(),
        favorites=tuple(favorites),
        skipped_invalid=skipped_invalid,
        detected_format="netscape_bookmarks_html",
    )


def parse_links_file(raw_text: str, filename_hint: str = "") -> ParsedLinksBundle:
    """Auto-detect and parse Bowser JSON, Chromium Bookmarks JSON, or Netscape HTML."""
    text = raw_text.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("The selected file is empty.")

    hint_lower = (filename_hint or "").strip().lower()
    is_html_hint = hint_lower.endswith((".html", ".htm"))
    is_json_hint = hint_lower.endswith(".json") or hint_lower == "bookmarks"

    if is_html_hint:
        return parse_netscape_bookmarks_html(text)

    if text.startswith("{") or is_json_hint:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON file: {exc.msg}") from exc
        if isinstance(data, dict) and isinstance(data.get("roots"), dict):
            return parse_chromium_bookmarks_json(text)
        return parse_bowser_json(text)

    if _NETSCAPE_SIGNATURE_RE.search(text):
        return parse_netscape_bookmarks_html(text)

    raise ValueError(
        "Unsupported file format. Select a Bowser .json backup, Edge/Chrome Bookmarks JSON, "
        "or a Netscape .html bookmarks file."
    )
