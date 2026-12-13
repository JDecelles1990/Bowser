"""Chromium-free StubViewport implementing ViewportProtocol for tests and UI preview."""

from __future__ import annotations

from io import BytesIO

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from src.core.viewport import (
    AiActionCallback,
    BoolCallback,
    BytesCallback,
    IntCallback,
    LoadFinishedCallback,
    LoadProgressCallback,
    TextCallback,
    TitleCallback,
    UrlCallback,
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
        self.redaction_active: bool = False
        self.redaction_apply_count: int = 0
        self.redaction_clear_count: int = 0
        self.last_apply_script: str = ""
        self.last_clear_script: str = ""
        self.fail_next_capture: bool = False

        self._on_url_changed: UrlCallback | None = None
        self._on_title_changed: TitleCallback | None = None
        self._on_load_progress: LoadProgressCallback | None = None
        self._on_load_finished: LoadFinishedCallback | None = None
        self._on_ai_action_requested: AiActionCallback | None = None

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
    ) -> None:
        self._on_url_changed = on_url_changed
        self._on_title_changed = on_title_changed
        self._on_load_progress = on_load_progress
        self._on_load_finished = on_load_finished
        self._on_ai_action_requested = on_ai_action_requested

    def set_stub_page_text(self, text: str) -> None:
        self._stub_page_text = text

    def set_stub_selection_text(self, text: str) -> None:
        self._stub_selection_text = text

    def set_stub_screenshot_bytes(self, data: bytes) -> None:
        self._stub_screenshot_bytes = data

    def trigger_stub_ai_action(self, action_id: str, selected_text: str | None = None) -> None:
        if self._on_ai_action_requested is not None:
            self._on_ai_action_requested(action_id, selected_text)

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
        self._apply_navigation(self.current_url())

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
        self.deleteLater()
