"""Viewport abstraction and URL normalization helpers (pure Python)."""

from __future__ import annotations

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
AiActionCallback = Callable[[str, str | None], None]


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
    ) -> None:
        """Register lifecycle callbacks for URL, title, load progress, and AI context menu."""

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


def normalize_url_input(raw: str) -> str:
    """Normalize user Spotlight/address input into a navigable URL or search query."""
    text = raw.strip()
    if not text:
        return "about:blank"

    lowered = text.lower()
    if lowered.startswith(("http://", "https://", "about:", "file://", "data:")):
        return text

    if " " not in text:
        host_part = text.split("/", 1)[0].split(":", 1)[0]
        if "." in host_part or host_part.lower() == "localhost":
            return f"https://{text}"

    return f"https://duckduckgo.com/?q={quote_plus(text)}"
