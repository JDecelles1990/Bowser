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

from src.core.models import SideApp
from src.core.viewport import ViewportFactory, ViewportProtocol
from src.ui.overlays import _make_emoji_btn


class SidePane(QFrame):
    """Right-hand Side-App container with compact neon glass emoji header."""

    mode_toggled = Signal(int)
    dock_toggled = Signal(bool)
    open_in_tab_requested = Signal(str, str)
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
        self._title_label.setText(f"{side_app.icon_emoji} {side_app.title}")
        self._update_mode_button(side_app.view_mode)

        expected_profile = f"side_app_{side_app.view_mode}"
        if self._viewport is None or self._viewport.profile_key() != expected_profile:
            self.dispose_viewport()
            self._viewport = self._viewport_factory(expected_profile, False, side_app.view_mode)
            widget = self._viewport.widget()
            self._viewport_host_layout.addWidget(widget)

        self._viewport.load_url(url_to_load)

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

    def _on_dock_clicked(self) -> None:
        self.set_floating(not self._is_floating)
        self.dock_toggled.emit(self._is_floating)

    def _on_reload_clicked(self) -> None:
        if self._viewport is not None:
            self._viewport.reload()

    def _on_open_in_tab_clicked(self) -> None:
        if self._active_app is None:
            return
        url = (
            self._viewport.current_url()
            if self._viewport is not None and self._viewport.current_url() != "about:blank"
            else self._active_app.url
        )
        self.open_in_tab_requested.emit(url, self._active_app.title)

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
