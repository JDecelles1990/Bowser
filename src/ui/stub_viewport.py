"""Chromium-free StubViewport implementing ViewportProtocol for tests and UI preview."""

from __future__ import annotations

from io import BytesIO

from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from src.core.viewport import (
    AiActionCallback,
    AiContextActionCallback,
    AnchorPos,
    AudibleCallback,
    BoolCallback,
    BytesCallback,
    CreateWindowCallback,
    IconCallback,
    IntCallback,
    LoadFinishedCallback,
    LoadProgressCallback,
    PermissionRequestCallback,
    ReadAloudCallback,
    SearchGoogleSidePanelCallback,
    SelectionDismissedCallback,
    SelectionQuickPillCallback,
    TextCallback,
    TitleCallback,
    UrlCallback,
    WindowCloseCallback,
)


def _default_stub_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (160, 90), (20, 27, 45)).save(buf, format="PNG")
    return buf.getvalue()


class StubViewport(QFrame):
    """Lightweight Qt widget implementing ViewportProtocol without QtWebEngine."""

    is_stub_viewport: bool = True

    def __init__(
        self,
        profile_key: str,
        is_ephemeral: bool = False,
        view_mode: str = "desktop",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StubViewport")
        self._profile_key = profile_key
        self._is_ephemeral = is_ephemeral
        self._view_mode = view_mode
        self._history: list[str] = []
        self._history_index: int = -1
        self._title: str = "New Tab"
        self._disposed: bool = False
        self._stub_page_text: str = ""
        self._stub_selection_text: str = ""
        self._stub_screenshot_bytes: bytes = b"\xff\xd8\xff\xe0STUB_JPEG"
        self._stub_png_bytes: bytes = _default_stub_png_bytes()
        self._stub_icon_bytes: bytes = b""
        self.redaction_active: bool = False
        self.redaction_apply_count: int = 0
        self.redaction_clear_count: int = 0
        self.last_apply_script: str = ""
        self.last_clear_script: str = ""
        self.fail_next_capture: bool = False
        self.zoom_factor: float = 1.0
        self.reload_count: int = 0
        self.hard_reload_count: int = 0
        self.find_queries: list[tuple[str, bool]] = []
        self.find_cleared_count: int = 0
        self.scroll_x: float = 0.0
        self.scroll_y: float = 0.0
        self.scroll_calls: list[tuple[float, float]] = []
        self.last_runtime_settings: dict[str, bool] = {}
        self._stub_audible: bool = False
        self._stub_muted: bool = False

        self._on_url_changed: UrlCallback | None = None
        self._on_title_changed: TitleCallback | None = None
        self._on_load_progress: LoadProgressCallback | None = None
        self._on_load_finished: LoadFinishedCallback | None = None
        self._on_ai_action_requested: AiActionCallback | None = None
        self._on_ai_context_action: AiContextActionCallback | None = None
        self._on_search_google_side_panel: SearchGoogleSidePanelCallback | None = None
        self._on_read_aloud: ReadAloudCallback | None = None
        self._on_selection_quick_pill_requested: SelectionQuickPillCallback | None = None
        self._on_selection_dismissed: SelectionDismissedCallback | None = None
        self._on_create_window: CreateWindowCallback | None = None
        self._on_window_close_requested: WindowCloseCallback | None = None
        self._on_audible_changed: AudibleCallback | None = None
        self._on_icon_changed: IconCallback | None = None
        self._on_permission_requested: PermissionRequestCallback | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame(self)
        card.setObjectName("StubViewportCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 20, 24, 20)
        card_layout.setSpacing(8)

        self._badge_label = QLabel(
            f"Profile: {profile_key} ({view_mode}"
            + (", ephemeral" if is_ephemeral else "")
            + ")",
            card,
        )
        self._badge_label.setProperty("class", "MutedLabel")
        self._title_label = QLabel(self._title, card)
        self._title_label.setProperty("class", "SectionTitle")
        self._url_label = QLabel("about:blank", card)
        self._url_label.setProperty("class", "MutedLabel")
        self._url_label.setWordWrap(True)

        card_layout.addWidget(self._badge_label)
        card_layout.addWidget(self._title_label)
        card_layout.addWidget(self._url_label)
        layout.addWidget(card)

    def widget(self) -> QWidget:
        return self

    def profile_key(self) -> str:
        return self._profile_key

    @property
    def view_mode(self) -> str:
        return self._view_mode

    @property
    def is_disposed(self) -> bool:
        return self._disposed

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
        self._on_url_changed = on_url_changed
        self._on_title_changed = on_title_changed
        self._on_load_progress = on_load_progress
        self._on_load_finished = on_load_finished
        self._on_ai_action_requested = on_ai_action_requested
        self._on_ai_context_action = on_ai_context_action
        self._on_search_google_side_panel = on_search_google_side_panel
        self._on_read_aloud = on_read_aloud
        self._on_selection_quick_pill_requested = on_selection_quick_pill_requested
        self._on_selection_dismissed = on_selection_dismissed
        self._on_create_window = on_create_window
        self._on_window_close_requested = on_window_close_requested
        self._on_audible_changed = on_audible_changed
        self._on_icon_changed = on_icon_changed
        self._on_permission_requested = on_permission_requested

    def apply_runtime_settings(
        self,
        *,
        smooth_scrolling: bool = True,
        clipboard_enabled: bool = True,
    ) -> None:
        self.last_runtime_settings = {
            "smooth_scrolling": bool(smooth_scrolling),
            "clipboard_enabled": bool(clipboard_enabled),
        }

    def trigger_stub_permission(self, origin: str, permission_type: str) -> list[bool]:
        decisions: list[bool] = []
        if self._on_permission_requested is not None:
            self._on_permission_requested(origin, permission_type, decisions.append)
        return decisions

    def set_stub_page_text(self, text: str) -> None:
        self._stub_page_text = text

    def set_stub_selection_text(self, text: str) -> None:
        self._stub_selection_text = text

    def set_stub_screenshot_bytes(self, data: bytes) -> None:
        self._stub_screenshot_bytes = data

    def trigger_stub_ai_action(self, action_id: str, selected_text: str | None = None) -> None:
        if self._on_ai_action_requested is not None:
            self._on_ai_action_requested(action_id, selected_text)

    def trigger_stub_context_ai_action(
        self,
        action_id: str,
        selected_text: str | None = None,
        anchor_global_pos: AnchorPos | None = None,
    ) -> None:
        if self._on_ai_context_action is not None:
            self._on_ai_context_action(action_id, selected_text, anchor_global_pos)
        elif self._on_ai_action_requested is not None:
            self._on_ai_action_requested(action_id, selected_text)

    def trigger_stub_google_side_search(self, selected_text: str) -> None:
        if self._on_search_google_side_panel is not None:
            self._on_search_google_side_panel(selected_text)

    def trigger_stub_read_aloud(self, selected_text: str) -> None:
        if self._on_read_aloud is not None:
            self._on_read_aloud(selected_text)

    def trigger_stub_selection_pill(
        self,
        selected_text: str,
        anchor_global_pos: AnchorPos = (400, 300),
    ) -> None:
        if self._on_selection_quick_pill_requested is not None:
            self._on_selection_quick_pill_requested(selected_text, anchor_global_pos)

    def trigger_stub_selection_dismissed(self) -> None:
        if self._on_selection_dismissed is not None:
            self._on_selection_dismissed()

    def trigger_stub_create_window(self, kind: str) -> object | None:
        if self._on_create_window is not None:
            return self._on_create_window(kind)
        return None

    def trigger_stub_window_close(self) -> None:
        if self._on_window_close_requested is not None:
            self._on_window_close_requested()

    def trigger_stub_audible(self, audible: bool) -> None:
        self._stub_audible = bool(audible)
        if self._on_audible_changed is not None:
            self._on_audible_changed(self._stub_audible)

    def native_page(self) -> object | None:
        return None

    def is_audible(self) -> bool:
        return self._stub_audible

    def is_muted(self) -> bool:
        return self._stub_muted

    def set_muted(self, muted: bool) -> None:
        self._stub_muted = bool(muted)

    def print_to_pdf(self, output_path: str, callback: BoolCallback | None = None) -> None:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"%PDF-1.4\n% Bowser stub PDF\n%%EOF\n")
        if callback is not None:
            callback(True)

    def extract_page_text(self, callback: TextCallback) -> None:
        if self._stub_page_text:
            callback(self._stub_page_text[:30000])
        else:
            url = self.current_url()
            fallback = f"{self._title} {url}" if url != "about:blank" else ""
            callback(fallback)

    def extract_selection_text(self, callback: TextCallback) -> None:
        callback(self._stub_selection_text)

    def capture_viewport_jpeg(self, callback: BytesCallback) -> None:
        callback(self._stub_screenshot_bytes)

    def set_stub_capture_png_bytes(self, data: bytes) -> None:
        self._stub_png_bytes = data

    def set_stub_icon_bytes(self, data: bytes) -> None:
        self._stub_icon_bytes = data

    def trigger_stub_icon(self, data: bytes | None = None) -> None:
        if data is not None:
            self._stub_icon_bytes = data
        if self._on_icon_changed is not None and self._stub_icon_bytes:
            self._on_icon_changed(self._stub_icon_bytes)

    def apply_redaction(self, script: str, callback: IntCallback) -> None:
        self.redaction_active = True
        self.redaction_apply_count += 1
        self.last_apply_script = script
        callback(1)

    def clear_redaction(self, script: str, callback: BoolCallback | None = None) -> None:
        self.redaction_active = False
        self.redaction_clear_count += 1
        self.last_clear_script = script
        if callback is not None:
            callback(True)

    def capture_viewport(self, callback: BytesCallback) -> None:
        if self.fail_next_capture:
            self.fail_next_capture = False
            raise RuntimeError("Simulated capture failure")
        callback(self._stub_png_bytes)

    def capture_thumbnail(self, callback: BytesCallback) -> None:
        callback(b"" if self._disposed else self._stub_png_bytes)

    def load_url(self, url: str) -> None:
        target = url.strip() or "about:blank"
        if self._history_index < len(self._history) - 1:
            self._history = self._history[: self._history_index + 1]
        if not self._history or self._history[-1] != target:
            self._history.append(target)
            self._history_index = len(self._history) - 1
        self._apply_navigation(target)

    def _apply_navigation(self, url: str) -> None:
        self._title = "New Tab" if url == "about:blank" else url
        self._title_label.setText(self._title)
        self._url_label.setText(url)
        if self._on_load_progress is not None:
            self._on_load_progress(100)
        if self._on_url_changed is not None:
            self._on_url_changed(url)
        if self._on_title_changed is not None:
            self._on_title_changed(self._title)
        if self._on_load_finished is not None:
            self._on_load_finished(True)

    def current_url(self) -> str:
        if 0 <= self._history_index < len(self._history):
            return self._history[self._history_index]
        return "about:blank"

    def title(self) -> str:
        return self._title

    def reload(self) -> None:
        self.reload_count += 1
        self._apply_navigation(self.current_url())

    def hard_reload(self) -> None:
        self.hard_reload_count += 1
        self._apply_navigation(self.current_url())

    def zoom_in(self) -> float:
        self.zoom_factor = round(min(3.0, self.zoom_factor + 0.10), 2)
        return self.zoom_factor

    def zoom_out(self) -> float:
        self.zoom_factor = round(max(0.25, self.zoom_factor - 0.10), 2)
        return self.zoom_factor

    def reset_zoom(self) -> float:
        self.zoom_factor = 1.0
        return self.zoom_factor

    def find_text(self, query: str, *, backward: bool = False) -> None:
        self.find_queries.append((query, bool(backward)))

    def clear_find(self) -> None:
        self.find_cleared_count += 1

    def scroll_by(self, dx: float, dy: float) -> None:
        self.scroll_x += float(dx)
        self.scroll_y += float(dy)
        self.scroll_calls.append((float(dx), float(dy)))

    def can_go_back(self) -> bool:
        return self._history_index > 0

    def can_go_forward(self) -> bool:
        return 0 <= self._history_index < len(self._history) - 1

    def go_back(self) -> None:
        if self.can_go_back():
            self._history_index -= 1
            self._apply_navigation(self._history[self._history_index])

    def go_forward(self) -> None:
        if self.can_go_forward():
            self._history_index += 1
            self._apply_navigation(self._history[self._history_index])

    def dispose(self) -> None:
        self._disposed = True
        self._on_url_changed = None
        self._on_title_changed = None
        self._on_load_progress = None
        self._on_load_finished = None
        self._on_ai_action_requested = None
        self._on_ai_context_action = None
        self._on_search_google_side_panel = None
        self._on_read_aloud = None
        self._on_selection_quick_pill_requested = None
        self._on_selection_dismissed = None
        self._on_create_window = None
        self._on_window_close_requested = None
        self._on_audible_changed = None
        self._on_icon_changed = None
        self._on_permission_requested = None
        self.deleteLater()
