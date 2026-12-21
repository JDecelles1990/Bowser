"""Qt 6 WebEngine viewport adapter implementing ViewportProtocol."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QObject, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QMouseEvent
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QWidget

try:
    from PySide6.QtWebEngineCore import QWebEnginePermission
except ImportError:  # pragma: no cover - Qt < 6.8 fallback
    QWebEnginePermission = None  # type: ignore[assignment,misc]

from src.core.ollama_actions import (
    SELECTION_ACTION_ORDER,
    get_action_spec,
    normalize_selection_text,
    select_context_menu_actions,
)
from src.core.permissions import normalize_origin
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

_EXTRACT_NON_EDITABLE_SELECTION_JS = """
(() => {
  try {
    const el = document.activeElement;
    if (el) {
      const tag = (el.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || el.isContentEditable) return "";
    }
    const sel = window.getSelection ? window.getSelection().toString() : "";
    return (sel || "").trim();
  } catch (e) {
    return "";
  }
})();
"""


class _SelectionReleaseFilter(QObject):
    """Lightweight event filter watching QWebEngineView & focus proxy for selection release."""

    def __init__(self, owner: "QtWebEngineViewport") -> None:
        super().__init__(None)
        self._owner = owner

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        etype = event.type()
        if etype == QEvent.Type.ChildAdded:
            self._owner._attach_focus_proxy_filter()
        elif etype in (QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self._owner._on_pointer_press_or_wheel()
        elif etype in (QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                gpos = event.globalPosition().toPoint()
                self._owner._on_selection_mouse_released((gpos.x(), gpos.y()))
        return False


class _BowserWebEnginePage(QWebEnginePage):
    """QWebEnginePage subclass routing createWindow to Bowser tabs or OAuth PopupDialogs."""

    def __init__(self, profile: Any, owner: "QtWebEngineViewport", parent: QWidget | None = None) -> None:
        super().__init__(profile, parent)
        self._owner = owner

    def createWindow(self, window_type: QWebEnginePage.WebWindowType) -> QWebEnginePage | None:  # noqa: N802
        mapping = {
            QWebEnginePage.WebWindowType.WebBrowserTab: "new_tab",
            QWebEnginePage.WebWindowType.WebBrowserBackgroundTab: "background_tab",
            QWebEnginePage.WebWindowType.WebBrowserDialog: "popup_dialog",
            QWebEnginePage.WebWindowType.WebBrowserWindow: "new_window",
        }
        kind = mapping.get(window_type, "new_tab")
        return self._owner._handle_create_window(kind)


class QtWebEngineViewport:
    """Thin Qt 6 WebEngine adapter isolated behind ViewportProtocol."""

    def __init__(
        self,
        profile: Any,
        profile_key: str,
        *,
        on_dispose: Any | None = None,
        smooth_scrolling: bool = True,
        clipboard_enabled: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        self._profile_key = profile_key
        self._on_dispose = on_dispose
        self._disposed = False

        self._view = QWebEngineView(parent)
        self._page = _BowserWebEnginePage(profile, self, self._view)
        self._view.setPage(self._page)
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self.apply_runtime_settings(
            smooth_scrolling=smooth_scrolling,
            clipboard_enabled=clipboard_enabled,
        )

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
        self._pending_pdf_callbacks: dict[str, BoolCallback] = {}

        self._pending_selection_anchor: AnchorPos = (0, 0)
        self._selection_timer = QTimer(self._view)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(180)
        self._selection_timer.timeout.connect(self._probe_selection_for_quick_pill)

        self._filtered_proxy: QWidget | None = None
        self._selection_filter = _SelectionReleaseFilter(self)
        self._view.installEventFilter(self._selection_filter)
        self._attach_focus_proxy_filter()

        self._view.urlChanged.connect(self._handle_url_changed)
        self._view.titleChanged.connect(self._handle_title_changed)
        self._view.loadProgress.connect(self._handle_load_progress)
        self._view.loadFinished.connect(self._handle_load_finished)
        self._view.iconChanged.connect(self._handle_icon_changed)
        self._view.customContextMenuRequested.connect(self._handle_context_menu)
        self._page.windowCloseRequested.connect(self._handle_window_close_requested)
        self._page.recentlyAudibleChanged.connect(self._handle_audible_changed)
        self._page.pdfPrintingFinished.connect(self._handle_pdf_printing_finished)

        self._uses_new_permission_api = hasattr(self._page, "permissionRequested")
        if self._uses_new_permission_api:
            self._page.permissionRequested.connect(self._handle_permission_requested)
        else:
            self._page.featurePermissionRequested.connect(
                self._handle_legacy_feature_permission
            )

    def apply_runtime_settings(
        self,
        *,
        smooth_scrolling: bool = True,
        clipboard_enabled: bool = True,
    ) -> None:
        """Apply GPU/animation and clipboard preferences directly on QWebEngineSettings."""
        if self._disposed or self._page is None:
            return
        settings = self._page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled,
            bool(smooth_scrolling),
        )
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard,
            bool(clipboard_enabled),
        )

    def _map_permission_type(self, raw_type: Any) -> str | None:
        if QWebEnginePermission is not None:
            pt = QWebEnginePermission.PermissionType
            mapping = {
                pt.MediaAudioCapture: "microphone",
                pt.MediaVideoCapture: "camera",
                pt.MediaAudioVideoCapture: "mic_and_camera",
                pt.Notifications: "notifications",
                pt.Geolocation: "geolocation",
                pt.ClipboardReadWrite: "clipboard",
            }
            if raw_type in mapping:
                return mapping[raw_type]
        return None

    def _handle_permission_requested(self, permission: Any) -> None:
        if self._disposed:
            return
        perm_type = self._map_permission_type(permission.permissionType())
        if perm_type is None:
            permission.deny()
            return
        origin = normalize_origin(permission.origin().toString())
        if not origin or self._on_permission_requested is None:
            permission.deny()
            return

        def _respond(granted: bool) -> None:
            if self._disposed:
                return
            try:
                if granted:
                    permission.grant()
                else:
                    permission.deny()
            except Exception:
                pass

        self._on_permission_requested(origin, perm_type, _respond)

    def _handle_legacy_feature_permission(self, security_origin: QUrl, feature: Any) -> None:
        if self._disposed or self._page is None:
            return
        legacy_map = {
            QWebEnginePage.Feature.MediaAudioCapture: "microphone",
            QWebEnginePage.Feature.MediaVideoCapture: "camera",
            QWebEnginePage.Feature.MediaAudioVideoCapture: "mic_and_camera",
            QWebEnginePage.Feature.Notifications: "notifications",
            QWebEnginePage.Feature.Geolocation: "geolocation",
        }
        perm_type = legacy_map.get(feature)
        if perm_type is None:
            self._page.setFeaturePermission(
                security_origin,
                feature,
                QWebEnginePage.PermissionPolicy.PermissionDeniedByUser,
            )
            return
        origin = normalize_origin(security_origin.toString())
        if not origin or self._on_permission_requested is None:
            self._page.setFeaturePermission(
                security_origin,
                feature,
                QWebEnginePage.PermissionPolicy.PermissionDeniedByUser,
            )
            return

        def _respond(granted: bool) -> None:
            if self._disposed or self._page is None:
                return
            policy = (
                QWebEnginePage.PermissionPolicy.PermissionGrantedByUser
                if granted
                else QWebEnginePage.PermissionPolicy.PermissionDeniedByUser
            )
            self._page.setFeaturePermission(security_origin, feature, policy)

        self._on_permission_requested(origin, perm_type, _respond)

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

    def _handle_create_window(self, kind: str) -> Any | None:
        if self._disposed or self._on_create_window is None:
            return None
        return self._on_create_window(kind)

    def _handle_window_close_requested(self) -> None:
        if not self._disposed and self._on_window_close_requested is not None:
            self._on_window_close_requested()

    def _handle_audible_changed(self, audible: bool) -> None:
        if not self._disposed and self._on_audible_changed is not None:
            self._on_audible_changed(bool(audible))

    def _handle_pdf_printing_finished(self, file_path: str, success: bool) -> None:
        cb = self._pending_pdf_callbacks.pop(file_path, None)
        if cb is None and self._pending_pdf_callbacks:
            _, cb = self._pending_pdf_callbacks.popitem()
        if cb is not None and not self._disposed:
            cb(bool(success))

    def _handle_icon_changed(self, icon: Any) -> None:
        if self._disposed or self._on_icon_changed is None or icon is None or icon.isNull():
            return
        pixmap = icon.pixmap(32, 32)
        if pixmap.isNull():
            return
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buf, "PNG")
        data = bytes(buf.data())
        buf.close()
        if data:
            self._on_icon_changed(data)

    def _attach_focus_proxy_filter(self) -> None:
        if self._disposed:
            return
        proxy = self._view.focusProxy()
        if proxy is None or proxy is self._filtered_proxy:
            return
        if self._filtered_proxy is not None:
            try:
                self._filtered_proxy.removeEventFilter(self._selection_filter)
            except RuntimeError:
                pass
        self._filtered_proxy = proxy
        proxy.installEventFilter(self._selection_filter)

    def _on_pointer_press_or_wheel(self) -> None:
        if self._disposed:
            return
        self._selection_timer.stop()
        if self._on_selection_dismissed is not None:
            self._on_selection_dismissed()

    def _on_selection_mouse_released(self, anchor_global: AnchorPos) -> None:
        if self._disposed or self._on_selection_quick_pill_requested is None:
            return
        self._pending_selection_anchor = anchor_global
        self._selection_timer.start()

    def _probe_selection_for_quick_pill(self) -> None:
        if self._disposed or self._page is None or self._on_selection_quick_pill_requested is None:
            return
        anchor = self._pending_selection_anchor

        def _on_result(raw: Any) -> None:
            if self._disposed:
                return
            cleaned = normalize_selection_text(raw if isinstance(raw, str) else "")
            if len(cleaned) >= 2:
                if self._on_selection_quick_pill_requested is not None:
                    self._on_selection_quick_pill_requested(cleaned, anchor)
            elif self._on_selection_dismissed is not None:
                self._on_selection_dismissed()

        self._page.runJavaScript(_EXTRACT_NON_EDITABLE_SELECTION_JS, _on_result)

    def _handle_context_menu(self, pos: QPoint) -> None:
        if self._disposed:
            return
        menu = self._view.createStandardContextMenu()
        req = self._view.lastContextMenuRequest()
        raw_selected = (req.selectedText() or "") if req is not None else ""
        selected_text = normalize_selection_text(raw_selected)
        global_pt = self._view.mapToGlobal(pos)
        anchor: AnchorPos = (global_pt.x(), global_pt.y())
        action_ids = select_context_menu_actions(selected_text)

        menu.addSeparator()
        if selected_text:
            google_act = menu.addAction("🔍 Search Google in Side Panel")
            google_act.triggered.connect(
                lambda _checked=False, sel=selected_text: self._emit_search_google_side_panel(sel)
            )
            speak_act = menu.addAction("🔊 Read Aloud (TTS/STT)")
            speak_act.triggered.connect(
                lambda _checked=False, sel=selected_text: self._emit_read_aloud(sel)
            )

        ai_menu = menu.addMenu("✨ Bowser AI")
        if selected_text:
            for aid in action_ids:
                if aid == "explain_error" and any(a in SELECTION_ACTION_ORDER for a in action_ids):
                    ai_menu.addSeparator()
                spec = get_action_spec(aid)
                act = ai_menu.addAction(f"{spec.emoji} {spec.label}")
                act.triggered.connect(
                    lambda _checked=False, a=aid, sel=selected_text, anc=anchor: (
                        self._emit_ai_context_action(a, sel, anc)
                    )
                )
        else:
            for aid in action_ids:
                spec = get_action_spec(aid)
                act = ai_menu.addAction(f"{spec.emoji} {spec.label}")
                act.triggered.connect(
                    lambda _checked=False, a=aid, anc=anchor: (
                        self._emit_ai_context_action(a, None, anc)
                    )
                )
        menu.exec(global_pt)
        menu.deleteLater()

    def _emit_ai_context_action(
        self,
        action_id: str,
        selected_text: str | None,
        anchor: AnchorPos | None,
    ) -> None:
        if self._on_ai_context_action is not None:
            self._on_ai_context_action(action_id, selected_text, anchor)
        elif self._on_ai_action_requested is not None:
            self._on_ai_action_requested(action_id, selected_text)

    def _emit_search_google_side_panel(self, selected_text: str) -> None:
        if self._on_search_google_side_panel is not None:
            self._on_search_google_side_panel(selected_text)

    def _emit_read_aloud(self, selected_text: str) -> None:
        if self._on_read_aloud is not None:
            self._on_read_aloud(selected_text)

    def _emit_ai_action(self, action_id: str, selected_text: str | None) -> None:
        self._emit_ai_context_action(action_id, selected_text, None)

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

    def capture_thumbnail(self, callback: BytesCallback) -> None:
        if self._disposed:
            callback(b"")
            return
        pixmap = self._view.grab()
        if pixmap.isNull():
            callback(b"")
            return
        if pixmap.width() > 640:
            pixmap = pixmap.scaledToWidth(640, Qt.TransformationMode.SmoothTransformation)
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

    def hard_reload(self) -> None:
        if self._page is not None:
            self._page.triggerAction(QWebEnginePage.WebAction.ReloadAndBypassCache)

    def zoom_in(self) -> float:
        factor = round(min(3.0, self._view.zoomFactor() + 0.10), 2)
        self._view.setZoomFactor(factor)
        return factor

    def zoom_out(self) -> float:
        factor = round(max(0.25, self._view.zoomFactor() - 0.10), 2)
        self._view.setZoomFactor(factor)
        return factor

    def reset_zoom(self) -> float:
        self._view.setZoomFactor(1.0)
        return 1.0

    def find_text(self, query: str, *, backward: bool = False) -> None:
        flags = (
            QWebEnginePage.FindFlag.FindBackward
            if backward
            else QWebEnginePage.FindFlag(0)
        )
        self._view.findText(query, flags)

    def clear_find(self) -> None:
        self._view.findText("")

    def scroll_by(self, dx: float, dy: float) -> None:
        """Scroll document.scrollingElement or nearest scrollable SPA container instantaneously."""
        if self._disposed or self._page is None or (dx == 0.0 and dy == 0.0):
            return
        js = (
            "(() => {"
            f"  const dx = {float(dx):.2f}, dy = {float(dy):.2f};"
            "  const se = document.scrollingElement || document.documentElement;"
            "  if (se && ((dy !== 0 && se.scrollHeight > se.clientHeight + 2) ||"
            "             (dx !== 0 && se.scrollWidth > se.clientWidth + 2))) {"
            "    se.scrollBy({ left: dx, top: dy, behavior: 'instant' });"
            "    return;"
            "  }"
            "  let el = document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2);"
            "  while (el && el !== document.body && el !== document.documentElement) {"
            "    const cs = window.getComputedStyle(el);"
            "    const oy = cs.overflowY;"
            "    if ((oy === 'auto' || oy === 'scroll' || oy === 'overlay') &&"
            "        el.scrollHeight > el.clientHeight + 2) {"
            "      el.scrollBy({ left: dx, top: dy, behavior: 'instant' });"
            "      return;"
            "    }"
            "    el = el.parentElement;"
            "  }"
            "  window.scrollBy({ left: dx, top: dy, behavior: 'instant' });"
            "})();"
        )
        self._page.runJavaScript(js)

    def native_page(self) -> Any | None:
        return None if self._disposed else self._page

    def is_audible(self) -> bool:
        if self._disposed or self._page is None:
            return False
        return bool(self._page.recentlyAudible())

    def is_muted(self) -> bool:
        if self._disposed or self._page is None:
            return False
        return bool(self._page.isAudioMuted())

    def set_muted(self, muted: bool) -> None:
        if self._disposed or self._page is None:
            return
        self._page.setAudioMuted(bool(muted))

    def print_to_pdf(self, output_path: str, callback: BoolCallback | None = None) -> None:
        if self._disposed or self._page is None:
            if callback is not None:
                callback(False)
            return
        if callback is not None:
            self._pending_pdf_callbacks[output_path] = callback
        self._page.printToPdf(output_path)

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
        self._selection_timer.stop()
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
        self._pending_pdf_callbacks.clear()

        try:
            self._view.removeEventFilter(self._selection_filter)
            if self._filtered_proxy is not None:
                self._filtered_proxy.removeEventFilter(self._selection_filter)
                self._filtered_proxy = None
        except Exception:
            pass

        try:
            self._view.urlChanged.disconnect(self._handle_url_changed)
            self._view.titleChanged.disconnect(self._handle_title_changed)
            self._view.loadProgress.disconnect(self._handle_load_progress)
            self._view.loadFinished.disconnect(self._handle_load_finished)
            self._view.iconChanged.disconnect(self._handle_icon_changed)
            self._view.customContextMenuRequested.disconnect(self._handle_context_menu)
            if self._page is not None:
                try:
                    self._page.setDevToolsPage(None)
                except Exception:
                    pass
                self._page.windowCloseRequested.disconnect(self._handle_window_close_requested)
                self._page.recentlyAudibleChanged.disconnect(self._handle_audible_changed)
                self._page.pdfPrintingFinished.disconnect(self._handle_pdf_printing_finished)
                if self._uses_new_permission_api:
                    self._page.permissionRequested.disconnect(self._handle_permission_requested)
                else:
                    self._page.featurePermissionRequested.disconnect(
                        self._handle_legacy_feature_permission
                    )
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
