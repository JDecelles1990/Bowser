"""Collapsible Right Side-App Pane supporting Mobile/Desktop isolation and Dock/Float."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.models import SideApp, SideAppViewMode
from src.core.viewport import ViewportFactory, ViewportProtocol
from src.ui.overlays import _make_emoji_btn


class SidePane(QFrame):
    """Right-hand Side-App container with compact neon glass emoji header."""

    mode_toggled = Signal(int)
    dock_toggled = Signal(bool)
    open_in_tab_requested = Signal(str, str)
    icon_changed = Signal(int, bytes)
    permission_requested = Signal(str, str, object)
    ai_context_action_requested = Signal(str, object, object)
    search_google_requested = Signal(str)
    read_aloud_requested = Signal(str)
    selection_quick_pill_requested = Signal(str, object)
    selection_dismissed = Signal()
    closed = Signal()

    def __init__(
        self,
        viewport_factory: ViewportFactory,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SidePane")
        self.setMinimumWidth(340)
        self._viewport_factory = viewport_factory
        self._active_app: SideApp | None = None
        self._adhoc_url: str | None = None
        self._adhoc_title: str = ""
        self._adhoc_view_mode: SideAppViewMode = "mobile"
        self._viewport: ViewportProtocol | None = None
        self._is_floating: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QFrame(self)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(6, 4, 6, 4)
        header_layout.setSpacing(6)

        self._title_label = QLabel("Side App", header)
        self._title_label.setProperty("class", "SectionTitle")
        header_layout.addWidget(self._title_label)
        header_layout.addStretch(1)

        self.mode_btn = _make_emoji_btn(
            "📱",
            "Toggle Mobile / Desktop User-Agent",
            header,
            object_name="SidePaneModeBtn",
        )
        self.dock_btn = _make_emoji_btn(
            "📌",
            "Toggle Docked / Floating Pane",
            header,
            object_name="SidePaneDockBtn",
        )
        self.reload_btn = _make_emoji_btn(
            "🔄",
            "Reload Side-App",
            header,
            object_name="SidePaneReloadBtn",
        )
        self.open_tab_btn = _make_emoji_btn(
            "↗",
            "Open Side-App URL in active workspace tab",
            header,
            object_name="SidePaneOpenTabBtn",
        )
        self.close_btn = _make_emoji_btn(
            "×",
            "Close Side Pane",
            header,
            object_name="SidePaneCloseBtn",
        )

        for btn in (
            self.mode_btn,
            self.dock_btn,
            self.reload_btn,
            self.open_tab_btn,
            self.close_btn,
        ):
            header_layout.addWidget(btn)

        self._viewport_host = QFrame(self)
        self._viewport_host_layout = QVBoxLayout(self._viewport_host)
        self._viewport_host_layout.setContentsMargins(0, 0, 0, 0)
        self._viewport_host_layout.setSpacing(0)

        root.addWidget(header)
        root.addWidget(self._viewport_host, stretch=1)

        self.mode_btn.clicked.connect(self._on_mode_clicked)
        self.dock_btn.clicked.connect(self._on_dock_clicked)
        self.reload_btn.clicked.connect(self._on_reload_clicked)
        self.open_tab_btn.clicked.connect(self._on_open_in_tab_clicked)
        self.close_btn.clicked.connect(self._on_close_clicked)

    @property
    def active_app(self) -> SideApp | None:
        return self._active_app

    @property
    def adhoc_url(self) -> str | None:
        return self._adhoc_url

    @property
    def adhoc_title(self) -> str:
        return self._adhoc_title

    @property
    def viewport(self) -> ViewportProtocol | None:
        return self._viewport

    @property
    def is_floating(self) -> bool:
        return self._is_floating

    def set_floating(self, floating: bool) -> None:
        self._is_floating = floating
        self.dock_btn.setProperty("active", floating)
        self.dock_btn.setToolTip(
            "Dock Side Pane into Focus Canvas"
            if floating
            else "Float Side Pane over Focus Canvas"
        )
        self.dock_btn.style().unpolish(self.dock_btn)
        self.dock_btn.style().polish(self.dock_btn)

    def _mount_profile_viewport(self, view_mode: SideAppViewMode) -> None:
        expected_profile = f"side_app_{view_mode}"
        if self._viewport is None or self._viewport.profile_key() != expected_profile:
            self.dispose_viewport()
            self._viewport = self._viewport_factory(expected_profile, False, view_mode)
            widget = self._viewport.widget()
            self._viewport_host_layout.addWidget(widget)

        self._viewport.set_callbacks(
            on_icon_changed=self._handle_viewport_icon_changed,
            on_permission_requested=self._handle_viewport_permission_requested,
            on_ai_context_action=lambda aid, sel, anc: self.ai_context_action_requested.emit(
                aid, sel, anc
            ),
            on_search_google_side_panel=lambda sel: self.search_google_requested.emit(sel),
            on_read_aloud=lambda sel: self.read_aloud_requested.emit(sel),
            on_selection_quick_pill_requested=lambda sel, anc: (
                self.selection_quick_pill_requested.emit(sel, anc)
            ),
            on_selection_dismissed=lambda: self.selection_dismissed.emit(),
        )

    def load_side_app(self, side_app: SideApp) -> None:
        """Mount or update the Side-App viewport using its isolated mobile/desktop profile."""
        url_to_load = side_app.url
        if (
            self._active_app is not None
            and self._active_app.id == side_app.id
            and self._viewport is not None
            and self._active_app.view_mode != side_app.view_mode
        ):
            current = self._viewport.current_url()
            if current and current != "about:blank":
                url_to_load = current

        self._active_app = side_app
        self._adhoc_url = None
        self._adhoc_title = ""
        prefix = (
            side_app.icon_emoji.strip()
            if side_app.icon_emoji and side_app.icon_emoji.strip() != "📌"
            else ""
        )
        self._title_label.setText(f"{prefix} {side_app.title}".strip())
        self._title_label.setToolTip(f"{side_app.title} — {url_to_load}")
        self._update_mode_button(side_app.view_mode)
        self._mount_profile_viewport(side_app.view_mode)
        assert self._viewport is not None
        self._viewport.load_url(url_to_load)

    def open_adhoc_url(
        self,
        url: str,
        title: str,
        *,
        prefer_mobile: bool = True,
    ) -> None:
        """Load an ad-hoc URL (e.g. Google Search) without replacing any pinned Side-App."""
        self._active_app = None
        self._adhoc_url = url
        self._adhoc_title = title
        self._adhoc_view_mode = "mobile" if prefer_mobile else "desktop"

        display = title if len(title) <= 36 else title[:33] + "…"
        self._title_label.setText(display)
        self._title_label.setToolTip(f"{title}\n{url}")
        self._update_mode_button(self._adhoc_view_mode)
        self._mount_profile_viewport(self._adhoc_view_mode)
        assert self._viewport is not None
        self._viewport.load_url(url)

    def _handle_viewport_icon_changed(self, icon_bytes: bytes) -> None:
        if self._active_app is not None and icon_bytes:
            self.icon_changed.emit(self._active_app.id, icon_bytes)

    def _handle_viewport_permission_requested(
        self,
        origin: str,
        permission_type: str,
        respond: object,
    ) -> None:
        self.permission_requested.emit(origin, permission_type, respond)

    def _update_mode_button(self, view_mode: str) -> None:
        if view_mode == "mobile":
            self.mode_btn.setText("📱")
            self.mode_btn.setToolTip("Mobile mode active — click to switch to Desktop")
        else:
            self.mode_btn.setText("🖥️")
            self.mode_btn.setToolTip("Desktop mode active — click to switch to Mobile")

    def _on_mode_clicked(self) -> None:
        if self._active_app is not None:
            self.mode_toggled.emit(self._active_app.id)
        elif self._adhoc_url is not None:
            next_mobile = self._adhoc_view_mode != "mobile"
            live_url = (
                self._viewport.current_url()
                if self._viewport is not None and self._viewport.current_url() != "about:blank"
                else self._adhoc_url
            )
            self.open_adhoc_url(live_url, self._adhoc_title, prefer_mobile=next_mobile)

    def _on_dock_clicked(self) -> None:
        self.set_floating(not self._is_floating)
        self.dock_toggled.emit(self._is_floating)

    def _on_reload_clicked(self) -> None:
        if self._viewport is not None:
            self._viewport.reload()

    def _on_open_in_tab_clicked(self) -> None:
        if self._active_app is not None:
            url = (
                self._viewport.current_url()
                if self._viewport is not None and self._viewport.current_url() != "about:blank"
                else self._active_app.url
            )
            self.open_in_tab_requested.emit(url, self._active_app.title)
        elif self._adhoc_url is not None:
            url = (
                self._viewport.current_url()
                if self._viewport is not None and self._viewport.current_url() != "about:blank"
                else self._adhoc_url
            )
            self.open_in_tab_requested.emit(url, self._adhoc_title or url)

    def _on_close_clicked(self) -> None:
        self.hide()
        self.closed.emit()

    def dispose_viewport(self) -> None:
        """Dispose the active Side-App viewport cleanly prior to profile teardown."""
        if self._viewport is not None:
            widget = self._viewport.widget()
            self._viewport_host_layout.removeWidget(widget)
            self._viewport.dispose()
            self._viewport = None
