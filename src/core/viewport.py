"""Viewport abstraction and URL normalization helpers (pure Python)."""

from __future__ import annotations

import zlib
from typing import Any, Callable, Protocol
from urllib.parse import quote_plus, urlsplit

UrlCallback = Callable[[str], None]
TitleCallback = Callable[[str], None]
LoadProgressCallback = Callable[[int], None]
LoadFinishedCallback = Callable[[bool], None]
TextCallback = Callable[[str], None]
BytesCallback = Callable[[bytes], None]
IntCallback = Callable[[int], None]
BoolCallback = Callable[[bool], None]
AnchorPos = tuple[int, int]
AiActionCallback = Callable[[str, str | None], None]
AiContextActionCallback = Callable[[str, str | None, AnchorPos | None], None]
SearchGoogleSidePanelCallback = Callable[[str], None]
ReadAloudCallback = Callable[[str], None]
SelectionQuickPillCallback = Callable[[str, AnchorPos], None]
SelectionDismissedCallback = Callable[[], None]
CreateWindowCallback = Callable[[str], Any | None]
WindowCloseCallback = Callable[[], None]
AudibleCallback = Callable[[bool], None]
IconCallback = Callable[[bytes], None]
PermissionRespondCallback = Callable[[bool], None]
PermissionRequestCallback = Callable[[str, str, PermissionRespondCallback], None]


class ViewportProtocol(Protocol):
    """Protocol decoupling UI containers from QtWebEngine or Stub viewports."""

    def widget(self) -> Any:
        """Return the underlying Qt widget to embed in layouts."""

    def profile_key(self) -> str:
        """Return the profile key associated with this viewport."""

    def load_url(self, url: str) -> None:
        """Navigate the viewport to the target URL."""

    def current_url(self) -> str:
        """Return the currently loaded URL."""

    def title(self) -> str:
        """Return the current page title."""

    def reload(self) -> None:
        """Reload the current page."""

    def hard_reload(self) -> None:
        """Reload the current page bypassing browser cache."""

    def zoom_in(self) -> float:
        """Increase zoom factor and return the new clamped factor."""

    def zoom_out(self) -> float:
        """Decrease zoom factor and return the new clamped factor."""

    def reset_zoom(self) -> float:
        """Reset zoom factor to 1.0 and return it."""

    def find_text(self, query: str, *, backward: bool = False) -> None:
        """Highlight matches for `query` in the active page."""

    def clear_find(self) -> None:
        """Clear active find-in-page highlights."""

    def scroll_by(self, dx: float, dy: float) -> None:
        """Scroll the active page (or nearest scrollable container) instantaneously."""

    def native_page(self) -> Any | None:
        """Return underlying QWebEnginePage for live viewports, or None for stubs."""

    def is_audible(self) -> bool:
        """Return True if the page is currently playing audio."""

    def is_muted(self) -> bool:
        """Return True if the page audio output is muted."""

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute page audio output."""

    def print_to_pdf(self, output_path: str, callback: BoolCallback | None = None) -> None:
        """Print the active page to a PDF file at `output_path`."""

    def go_back(self) -> None:
        """Navigate back in history if available."""

    def go_forward(self) -> None:
        """Navigate forward in history if available."""

    def can_go_back(self) -> bool:
        """Return whether back navigation is possible."""

    def can_go_forward(self) -> bool:
        """Return whether forward navigation is possible."""

    def set_callbacks(
        self,
        *,
        on_url_changed: UrlCallback | None = None,
        on_title_changed: TitleCallback | None = None,
        on_load_progress: LoadProgressCallback | None = None,
        on_load_finished: LoadFinishedCallback | None = None,
        on_ai_action_requested: AiActionCallback | None = None,
        on_ai_context_action: AiContextActionCallback | None = None,
        on_search_google_side_panel: SearchGoogleSidePanelCallback | None = None,
        on_read_aloud: ReadAloudCallback | None = None,
        on_selection_quick_pill_requested: SelectionQuickPillCallback | None = None,
        on_selection_dismissed: SelectionDismissedCallback | None = None,
        on_create_window: CreateWindowCallback | None = None,
        on_window_close_requested: WindowCloseCallback | None = None,
        on_audible_changed: AudibleCallback | None = None,
        on_icon_changed: IconCallback | None = None,
        on_permission_requested: PermissionRequestCallback | None = None,
    ) -> None:
        """Register lifecycle callbacks for URL, title, load, icon, AI, and permissions."""

    def extract_page_text(self, callback: TextCallback) -> None:
        """Asynchronously extract cleaned readable text from the active page."""

    def extract_selection_text(self, callback: TextCallback) -> None:
        """Asynchronously extract currently selected text on the active page."""

    def capture_viewport_jpeg(self, callback: BytesCallback) -> None:
        """Asynchronously capture the visible viewport as JPEG bytes."""

    def apply_redaction(self, script: str, callback: IntCallback) -> None:
        """Execute a redaction JS injector and return blurred match count."""

    def clear_redaction(self, script: str, callback: BoolCallback | None = None) -> None:
        """Execute the redaction cleanup JS and optionally report completion."""

    def capture_viewport(self, callback: BytesCallback) -> None:
        """Capture the visible viewport as lossless PNG bytes for compositing."""

    def capture_thumbnail(self, callback: BytesCallback) -> None:
        """Capture the visible viewport as downscaled PNG bytes for tab thumbnails."""

    def dispose(self) -> None:
        """Release page and widget resources prior to profile shutdown."""


# Signature: (profile_key, is_ephemeral, view_mode) -> ViewportProtocol
ViewportFactory = Callable[[str, bool, str], ViewportProtocol]


def extract_hostname(url: str) -> str:
    """Return lowercase hostname without port or trailing dot (empty for non-host URLs)."""
    text = url.strip()
    if not text:
        return ""
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    host = parsed.hostname or ""
    return host.strip().rstrip(".").lower()


NEON_MONOGRAM_PALETTE = (
    "#00E5FF",
    "#A855F7",
    "#22C55E",
    "#F59E0B",
    "#EC4899",
    "#38BDF8",
    "#FB7185",
    "#34D399",
)


def hostname_monogram(url: str, title: str = "", *, max_chars: int = 2) -> str:
    """Return a clean uppercase monogram (1-2 chars) from a URL hostname or title."""
    host = extract_hostname(url)
    if host.startswith("www."):
        host = host[4:]
    primary = host.split(".", 1)[0] if host else ""
    for source in (primary, host, title or ""):
        chars = [ch for ch in source if ch.isalnum()]
        if chars:
            return "".join(chars[: max(1, max_chars)]).upper()
    return "🌐"


def monogram_color(seed: str) -> str:
    """Return a deterministic neon accent color for a monogram seed."""
    key = (seed or "bowser").encode("utf-8", errors="ignore")
    return NEON_MONOGRAM_PALETTE[zlib.crc32(key) % len(NEON_MONOGRAM_PALETTE)]


def normalize_url_input(raw: str) -> str:
    """Normalize user Spotlight/address input into a navigable URL or search query."""
    text = raw.strip()
    if not text:
        return "about:blank"

    lowered = text.lower()
    if lowered.startswith(("http://", "https://", "about:", "chrome://", "file://", "data:")):
        return text

    if " " not in text:
        host_part = text.split("/", 1)[0].split(":", 1)[0]
        if "." in host_part or host_part.lower() == "localhost":
            return f"https://{text}"

    return f"https://duckduckgo.com/?q={quote_plus(text)}"
