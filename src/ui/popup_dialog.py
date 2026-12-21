"""Top-level frameless Dark Neon Glass popup dialog for OAuth/SSO flows."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QCloseEvent, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.core.viewport import ViewportFactory, ViewportProtocol, extract_hostname
from src.ui.overlays import _make_emoji_btn
from src.ui.theme import clamp_rect_to_screen


class PopupDialog(QFrame):
    """Top-level popup sharing the opener's exact QWebEngineProfile for SSO cookies/window.opener."""

    promote_requested = Signal(str, str)
    permission_requested = Signal(str, str, bool, object)
    closed = Signal(object)

    def __init__(
        self,
        viewport_factory: ViewportFactory,
        *,
        opener_profile_key: str,
        opener_is_ephemeral: bool,
        opener_view_mode: str = "desktop",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PopupDialog")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setWindowTitle("Bowser Popup")
        self._opener_profile_key = opener_profile_key
        self._opener_is_ephemeral = opener_is_ephemeral
        self._disposed = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(6, 2, 4, 2)
        header.setSpacing(6)

        self.title_label = QLabel("Popup", self)
        self.title_label.setProperty("class", "SectionTitle")
        self.title_label.setWordWrap(False)

        self.promote_btn = _make_emoji_btn(
            "↗",
            "Open popup URL in active workspace tab",
            self,
            object_name="PopupPromoteBtn",
        )
        self.close_btn = _make_emoji_btn(
            "×",
            "Close popup",
            self,
            object_name="PopupCloseBtn",
        )
        self.promote_btn.clicked.connect(self._on_promote_clicked)
        self.close_btn.clicked.connect(self.close)

        header.addWidget(self.title_label, stretch=1)
        header.addWidget(self.promote_btn)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self.viewport: ViewportProtocol = viewport_factory(
            opener_profile_key,
            opener_is_ephemeral,
            opener_view_mode,
        )
        self.viewport.set_callbacks(
            on_url_changed=self._on_url_changed,
            on_title_changed=self._on_title_changed,
            on_window_close_requested=self._on_window_close_requested,
            on_permission_requested=lambda origin, ptype, respond: self.permission_requested.emit(
                origin, ptype, opener_is_ephemeral, respond
            ),
        )
        root.addWidget(self.viewport.widget(), stretch=1)

        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            desired = QRect(
                avail.x() + max(0, (avail.width() - 560) // 2),
                avail.y() + max(0, (avail.height() - 680) // 2),
                min(560, avail.width()),
                min(680, avail.height()),
            )
            self.setGeometry(clamp_rect_to_screen(desired, avail))
        else:
            self.resize(560, 680)

    @property
    def opener_profile_key(self) -> str:
        return self._opener_profile_key

    @property
    def is_disposed(self) -> bool:
        return self._disposed

    def _refresh_header(self, url: str = "", title: str = "") -> None:
        host = extract_hostname(url or self.viewport.current_url())
        label = (title or "").strip() or host or "Popup"
        if host and host not in label:
            label = f"{host} — {label}"
        display = label if len(label) <= 48 else label[:45] + "…"
        self.title_label.setText(display)
        self.title_label.setToolTip(f"{title}\n{url or self.viewport.current_url()}".strip())
        self.setWindowTitle(display)

    def _on_url_changed(self, url: str) -> None:
        self._refresh_header(url=url, title=self.viewport.title())

    def _on_title_changed(self, title: str) -> None:
        self._refresh_header(url=self.viewport.current_url(), title=title)

    def _on_window_close_requested(self) -> None:
        self.close()

    def _on_promote_clicked(self) -> None:
        url = self.viewport.current_url()
        title = self.viewport.title() or url
        if url and url != "about:blank":
            self.promote_requested.emit(url, title)
        self.close()

    def dispose(self) -> None:
        """Idempotently dispose popup viewport/page BEFORE ProfileManager.shutdown()."""
        if self._disposed:
            return
        self._disposed = True
        self.viewport.dispose()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.dispose()
        self.closed.emit(self)
        super().closeEvent(event)
