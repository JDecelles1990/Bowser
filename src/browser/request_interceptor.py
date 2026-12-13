"""QtWebEngine IO-thread URL interceptor delegating strictly to pure-Python ShieldPolicy."""

from __future__ import annotations

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor

from src.core.shield_policy import ShieldPolicy


class BowserUrlRequestInterceptor(QWebEngineUrlRequestInterceptor):
    """Intercepts Chromium requests on the IO thread without touching Qt widgets or SQLite."""

    # Connected to MainWindow using Qt.ConnectionType.QueuedConnection.
    request_blocked = Signal(str, str, str)

    def __init__(self, policy: ShieldPolicy, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._policy = policy

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:  # noqa: N802
        url = info.requestUrl().toString()
        method = bytes(info.requestMethod()).decode("ascii", errors="ignore").upper() or "GET"
        is_main_frame = (
            info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        )
        decision = self._policy.evaluate(url, method, is_main_frame=is_main_frame)

        if decision.action == "block":
            info.block(True)
            self.request_blocked.emit(decision.hostname, decision.method, decision.url)
        elif decision.action == "redirect" and decision.scrubbed_url:
            info.redirect(QUrl(decision.scrubbed_url))
