"""Qt 6 WebEngine viewport adapter implementing ViewportProtocol."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QBuffer, QIODevice, QPoint, Qt, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QWidget

from src.core.ollama_actions import get_action_spec, select_context_menu_actions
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

_EXTRACT_TEXT_JS = """
(() => {
  try {
    const root = document.body ? document.body.cloneNode(true) : null;
    if (!root) return "";
    const drop = root.querySelectorAll("script, style, noscript, nav, footer, aside, svg");
    for (const el of drop) el.remove();
    const raw = (root.innerText || root.textContent || "").replace(/\\s+/g, " ").trim();
    return raw.slice(0, 30000);
  } catch (e) {
    return "";
  }
})();
"""

_EXTRACT_SELECTION_JS = """
(() => {
  try {
    const sel = window.getSelection ? window.getSelection().toString() : "";
    return (sel || "").trim();
  } catch (e) {
    return "";
  }
})();
"""


class QtWebEngineViewport:
    """Thin Qt 6 WebEngine adapter isolated behind ViewportProtocol."""

    def __init__(
        self,
        profile: Any,
        profile_key: str,
        *,
        on_dispose: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self._profile_key = profile_key
        self._on_dispose = on_dispose
        self._disposed = False

        self._view = QWebEngineView(parent)
        self._page = QWebEnginePage(profile, self._view)
        self._view.setPage(self._page)
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self._on_url_changed: UrlCallback | None = None
        self._on_title_changed: TitleCallback | None = None
        self._on_load_progress: LoadProgressCallback | None = None
        self._on_load_finished: LoadFinishedCallback | None = None
        self._on_ai_action_requested: AiActionCallback | None = None

        self._view.urlChanged.connect(self._handle_url_changed)
        self._view.titleChanged.connect(self._handle_title_changed)
        self._view.loadProgress.connect(self._handle_load_progress)
        self._view.loadFinished.connect(self._handle_load_finished)
        self._view.customContextMenuRequested.connect(self._handle_context_menu)

    def _handle_url_changed(self, qurl: QUrl) -> None:
        if self._on_url_changed is not None:
            self._on_url_changed(qurl.toString())

    def _handle_title_changed(self, title: str) -> None:
        if self._on_title_changed is not None:
            self._on_title_changed(title)

    def _handle_load_progress(self, progress: int) -> None:
        if self._on_load_progress is not None:
            self._on_load_progress(progress)

    def _handle_load_finished(self, ok: bool) -> None:
        if self._on_load_finished is not None:
            self._on_load_finished(bool(ok))

    def _handle_context_menu(self, pos: QPoint) -> None:
        if self._disposed:
            return
        menu = self._view.createStandardContextMenu()
        req = self._view.lastContextMenuRequest()
        selected_text = (req.selectedText() or "").strip() if req is not None else ""
        action_ids = select_context_menu_actions(selected_text)

        menu.addSeparator()
        ai_menu = menu.addMenu("✨ Bowser AI")
        for aid in action_ids:
            spec = get_action_spec(aid)
            act = ai_menu.addAction(f"{spec.emoji} {spec.label}")
            act.triggered.connect(
                lambda _checked=False, a=aid, sel=selected_text: self._emit_ai_action(
                    a, sel or None
                )
            )
        menu.exec(self._view.mapToGlobal(pos))
        menu.deleteLater()

    def _emit_ai_action(self, action_id: str, selected_text: str | None) -> None:
        if self._on_ai_action_requested is not None:
            self._on_ai_action_requested(action_id, selected_text)

    def widget(self) -> QWidget:
        return self._view

    def profile_key(self) -> str:
        return self._profile_key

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

    def extract_page_text(self, callback: TextCallback) -> None:
        if self._disposed or self._page is None:
            callback("")
            return
        self._page.runJavaScript(
            _EXTRACT_TEXT_JS,
            lambda result: callback(result if isinstance(result, str) else ""),
        )

    def extract_selection_text(self, callback: TextCallback) -> None:
        if self._disposed or self._page is None:
            callback("")
            return
        self._page.runJavaScript(
            _EXTRACT_SELECTION_JS,
            lambda result: callback(result if isinstance(result, str) else ""),
        )

    def capture_viewport_jpeg(self, callback: BytesCallback) -> None:
        if self._disposed:
            callback(b"")
            return
        pixmap = self._view.grab()
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buf, "JPEG", 82)
        data = bytes(buf.data())
        buf.close()
        callback(data)

    def apply_redaction(self, script: str, callback: IntCallback) -> None:
        if self._disposed or self._page is None:
            callback(0)
            return
        self._page.runJavaScript(
            script,
            lambda result: callback(int(result) if isinstance(result, (int, float)) else 0),
        )

    def clear_redaction(self, script: str, callback: BoolCallback | None = None) -> None:
        if self._disposed or self._page is None:
            if callback is not None:
                callback(False)
            return
        self._page.runJavaScript(
            script,
            lambda result: callback(bool(result)) if callback is not None else None,
        )

    def capture_viewport(self, callback: BytesCallback) -> None:
        if self._disposed:
            callback(b"")
            return
        pixmap = self._view.grab()
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buf, "PNG")
        data = bytes(buf.data())
        buf.close()
        callback(data)

    def load_url(self, url: str) -> None:
        target = url.strip() or "about:blank"
        self._view.setUrl(QUrl(target))

    def current_url(self) -> str:
        return self._view.url().toString() or "about:blank"

    def title(self) -> str:
        return self._view.title() or self.current_url()

    def reload(self) -> None:
        self._view.reload()

    def can_go_back(self) -> bool:
        return self._view.history().canGoBack()

    def can_go_forward(self) -> bool:
        return self._view.history().canGoForward()

    def go_back(self) -> None:
        self._view.back()

    def go_forward(self) -> None:
        self._view.forward()

    def dispose(self) -> None:
        """Delete QWebEnginePage before QWebEngineView and profile teardown."""
        if self._disposed:
            return
        self._disposed = True
        self._on_url_changed = None
        self._on_title_changed = None
        self._on_load_progress = None
        self._on_load_finished = None
        self._on_ai_action_requested = None

        try:
            self._view.urlChanged.disconnect(self._handle_url_changed)
            self._view.titleChanged.disconnect(self._handle_title_changed)
            self._view.loadProgress.disconnect(self._handle_load_progress)
            self._view.loadFinished.disconnect(self._handle_load_finished)
            self._view.customContextMenuRequested.disconnect(self._handle_context_menu)
        except Exception:
            pass

        self._view.stop()
        # Detach and delete the page explicitly so it never outlives its QWebEngineProfile.
        page = self._page
        self._page = None
        self._view.setPage(None)  # type: ignore[arg-type]
        if page is not None:
            page.deleteLater()
        self._view.deleteLater()

        if self._on_dispose is not None:
            self._on_dispose(self)
            self._on_dispose = None
