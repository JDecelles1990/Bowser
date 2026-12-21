"""Toggleable top-level Dark Neon Glass DevTools window (F12, lazy QtWebEngine import)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QCloseEvent, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.core.viewport import ViewportProtocol
from src.ui.overlays import _make_emoji_btn
from src.ui.theme import clamp_rect_to_screen


class DevToolsWindow(QFrame):
    """Top-level DevTools inspector bound cleanly to the active page (stub-safe offscreen)."""

    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DevToolsWindow")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setWindowTitle("Bowser DevTools")

        self._inspected_page: Any | None = None
        self._devtools_view: Any | None = None
        self._devtools_page: Any | None = None
        self._devtools_profile: Any | None = None
        self._bound_tab_title: str = ""
        self._bound_url: str = ""
        self._is_attached: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(6, 2, 4, 2)
        header.setSpacing(6)
        self.title_label = QLabel("🛠️ DevTools", self)
        self.title_label.setProperty("class", "SectionTitle")
        self.close_btn = _make_emoji_btn(
            "×",
            "Close DevTools (F12)",
            self,
            object_name="DevToolsCloseBtn",
        )
        self.close_btn.clicked.connect(self.close)
        header.addWidget(self.title_label, stretch=1)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self._host_layout = QVBoxLayout()
        self._host_layout.setContentsMargins(0, 0, 0, 0)
        self._host_layout.setSpacing(0)
        root.addLayout(self._host_layout, stretch=1)

        self.stub_label = QLabel("No active tab attached.", self)
        self.stub_label.setProperty("class", "MutedLabel")
        self.stub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._host_layout.addWidget(self.stub_label)

        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            desired = QRect(
                avail.x() + max(0, (avail.width() - 960) // 2),
                avail.y() + max(0, avail.height() - min(520, avail.height()) - 24),
                min(960, avail.width()),
                min(480, avail.height()),
            )
            self.setGeometry(clamp_rect_to_screen(desired, avail))
        else:
            self.resize(960, 480)

    @property
    def is_attached(self) -> bool:
        return self._is_attached

    @property
    def bound_tab_title(self) -> str:
        return self._bound_tab_title

    @property
    def bound_url(self) -> str:
        return self._bound_url

    def _dispose_live_devtools_view(self) -> None:
        if self._devtools_view is not None:
            self._host_layout.removeWidget(self._devtools_view)
            try:
                self._devtools_view.setPage(None)
            except Exception:
                pass
            if self._devtools_page is not None:
                self._devtools_page.deleteLater()
            self._devtools_view.deleteLater()
        self._devtools_page = None
        self._devtools_view = None
        self._devtools_profile = None

    def detach(self) -> None:
        """Detach DevTools from the currently inspected page cleanly."""
        if self._inspected_page is not None:
            try:
                self._inspected_page.setDevToolsPage(None)
            except Exception:
                pass
            self._inspected_page = None
        self._dispose_live_devtools_view()
        self._is_attached = False
        self._bound_tab_title = ""
        self._bound_url = ""
        self.title_label.setText("🛠️ DevTools")
        self.stub_label.setText("No active tab attached.")
        self.stub_label.show()

    def attach_to_viewport(self, viewport: ViewportProtocol | None, title: str = "") -> None:
        """Bind DevTools to `viewport`'s native QWebEnginePage (or stub display offscreen)."""
        if self._inspected_page is not None:
            try:
                self._inspected_page.setDevToolsPage(None)
            except Exception:
                pass
            self._inspected_page = None

        if viewport is None:
            self.detach()
            return

        url = viewport.current_url()
        label = (title or viewport.title() or url).strip() or "Active Tab"
        short = label if len(label) <= 48 else label[:45] + "…"
        self._bound_tab_title = label
        self._bound_url = url
        self._is_attached = True
        self.title_label.setText(f"🛠️ DevTools — {short}")
        self.setWindowTitle(f"Bowser DevTools — {short}")

        native_page = viewport.native_page()
        if native_page is None:
            self._dispose_live_devtools_view()
            self.stub_label.setText(f"Stub DevTools attached to:\n{label}\n{url}")
            self.stub_label.show()
            return

        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebEngineWidgets import QWebEngineView

        profile = native_page.profile()
        if self._devtools_view is None or self._devtools_profile is not profile:
            self._dispose_live_devtools_view()
            self._devtools_profile = profile
            self._devtools_view = QWebEngineView(self)
            self._devtools_page = QWebEnginePage(profile, self._devtools_view)
            self._devtools_view.setPage(self._devtools_page)
            self._host_layout.addWidget(self._devtools_view)

        self.stub_label.hide()
        self._inspected_page = native_page
        native_page.setDevToolsPage(self._devtools_page)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.detach()
        self.closed.emit()
        super().closeEvent(event)
