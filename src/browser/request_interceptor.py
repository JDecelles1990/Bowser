"""QtWebEngine IO-thread URL interceptor delegating strictly to pure-Python ShieldPolicy."""

from __future__ import annotations

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor

from src.core.shield_policy import ShieldPolicy


class BowserUrlRequestInterceptor(QWebEngineUrlRequestInterceptor):
    """Intercepts Chromium requests on the IO thread without touching Qt widgets or SQLite."""

    # Connected to MainWindow using Qt.ConnectionType.QueuedConnection.
    request_blocked = Signal(str, str, str)
    ad_blocked = Signal(str)

    def __init__(self, policy: ShieldPolicy, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._policy = policy

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:  # noqa: N802
        url = info.requestUrl().toString()
        method = bytes(info.requestMethod()).decode("ascii", errors="ignore").upper() or "GET"
        is_main_frame = (
            info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        )
        first_party_host = info.firstPartyUrl().host() if not is_main_frame else ""
        decision = self._policy.evaluate(
            url,
            method,
            is_main_frame=is_main_frame,
            first_party_host=first_party_host,
        )

        if decision.action == "block":
            info.block(True)
            if decision.reason == "adblock":
                self.ad_blocked.emit(first_party_host or decision.hostname)
            else:
                self.request_blocked.emit(decision.hostname, decision.method, decision.url)
        elif decision.action == "redirect" and decision.scrubbed_url:
            info.redirect(QUrl(decision.scrubbed_url))
