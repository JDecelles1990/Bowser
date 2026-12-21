"""Native PySide6 4-zone Workspaces & Tabs Overview Page."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QDrag, QDragEnterEvent, QDropEvent, QIcon, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.core.models import Favorite, Tab, WebMemoryHit, Workspace
from src.services.browser_service import BrowserService, WorkspaceOverviewItem
from src.services.web_memory_service import WebMemoryService
from src.ui.overlays import _make_emoji_btn

MIME_TAB_ID = "application/x-bowser-tab-id"


def _configure_favorite_chip(chip: QPushButton, fav: Favorite) -> None:
    """Apply cached 16x16 favicon icon (or clean label without 📌) to an Overview chip."""
    chip.setProperty("class", "FavoriteChip")
    chip.setToolTip(fav.url)
    chip.setCursor(Qt.CursorShape.PointingHandCursor)

    pixmap: QPixmap | None = None
    if fav.favicon_path:
        fpath = Path(fav.favicon_path)
        if fpath.is_file():
            loaded = QPixmap(str(fpath))
            if not loaded.isNull():
                pixmap = loaded

    if pixmap is not None:
        scaled = pixmap.scaled(
            16,
            16,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        chip.setIcon(QIcon(scaled))
        chip.setIconSize(QSize(16, 16))
        chip.setText(fav.title)
    else:
        emoji = (fav.icon_emoji or "").strip()
        chip.setText(f"{emoji} {fav.title}" if emoji and emoji != "📌" else fav.title)


class TabCard(QFrame):
    """Draggable tab card rendered inside a Persistent Workspace Column."""

    activated = Signal(int, int)
    close_requested = Signal(int)
    mute_toggled = Signal(int)

    def __init__(
        self,
        tab: Tab,
        parent: QWidget | None = None,
        *,
        thumb_bytes: bytes | None = None,
        audio_state: tuple[bool, bool] = (False, False),
    ) -> None:
        super().__init__(parent)
        self.tab = tab
        self.setObjectName("TabCard")
        self.setProperty("active", tab.is_active)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drag_start_pos: QPoint | None = None
        self.thumb_label: QLabel | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 8, 8)
        layout.setSpacing(6)

        if thumb_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(thumb_bytes) and not pixmap.isNull():
                scaled = pixmap.scaled(
                    64,
                    36,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                if scaled.width() > 64 or scaled.height() > 36:
                    crop_x = max(0, (scaled.width() - 64) // 2)
                    crop_y = max(0, (scaled.height() - 36) // 2)
                    scaled = scaled.copy(crop_x, crop_y, 64, 36)
                self.thumb_label = QLabel(self)
                self.thumb_label.setObjectName("TabCardThumb")
                self.thumb_label.setFixedSize(64, 36)
                self.thumb_label.setPixmap(scaled)
                layout.addWidget(self.thumb_label)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        title_lbl = QLabel(tab.title or "Untitled", self)
        title_lbl.setProperty("class", "SectionTitle")
        title_lbl.setWordWrap(False)

        url_preview = tab.url if len(tab.url) <= 40 else tab.url[:37] + "..."
        url_lbl = QLabel(url_preview, self)
        url_lbl.setProperty("class", "MutedLabel")

        text_col.addWidget(title_lbl)
        text_col.addWidget(url_lbl)

        is_audible, is_muted = audio_state
        self.mute_btn = _make_emoji_btn(
            "🔇" if is_muted else "🔊",
            "Unmute tab" if is_muted else "Mute tab",
            self,
            object_name="TabCardMuteBtn",
        )
        self.mute_btn.clicked.connect(lambda: self.mute_toggled.emit(self.tab.id))
        self.mute_btn.setVisible(bool(is_audible or is_muted))

        self.close_btn = _make_emoji_btn("×", "Close tab", self)
        self.close_btn.clicked.connect(lambda: self.close_requested.emit(self.tab.id))

        layout.addLayout(text_col, stretch=1)
        layout.addWidget(self.mute_btn)
        layout.addWidget(self.close_btn)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength() >= 10
        ):
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_TAB_ID, str(self.tab.id).encode("utf-8"))
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)
            self._drag_start_pos = None
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._drag_start_pos is not None
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength() < 10
        ):
            self.activated.emit(self.tab.workspace_id, self.tab.id)
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)


class WorkspaceColumn(QFrame):
    """Persistent Workspace Column with solid neon top edge, favorites, and drop target."""

    tab_activated = Signal(int, int)
    tab_closed = Signal(int)
    tab_mute_toggled = Signal(int)
    tab_dropped = Signal(int, int, int)
    new_tab_requested = Signal(int)
    hibernate_toggled = Signal(int)
    favorite_clicked = Signal(int, str)

    def __init__(
        self,
        item: WorkspaceOverviewItem,
        parent: QWidget | None = None,
        *,
        thumbnail_provider: Callable[[int], bytes | None] | None = None,
        audio_state_provider: Callable[[int], tuple[bool, bool]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace = item.workspace
        self.setObjectName("WorkspaceColumn")
        self.setProperty("hibernated", item.workspace.is_hibernated)
        self.setFixedWidth(290)
        self.setAcceptDrops(True)

        # Solid neon top edge tinted to this workspace's accent color.
        self.setStyleSheet(
            f"#WorkspaceColumn {{ border-top: 3px solid {item.workspace.accent_hex}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        title_lbl = QLabel(item.workspace.name, self)
        title_lbl.setProperty("class", "SectionTitle")

        count_lbl = QLabel(f"({len(item.tabs)})", self)
        count_lbl.setProperty("class", "MutedLabel")

        self.hibernate_btn = _make_emoji_btn(
            "🌙",
            "Wake workspace" if item.workspace.is_hibernated else "Hibernate workspace (Alt+H)",
            self,
        )
        self.hibernate_btn.setProperty("active", item.workspace.is_hibernated)
        self.hibernate_btn.clicked.connect(
            lambda: self.hibernate_toggled.emit(self.workspace.id)
        )

        self.add_tab_btn = _make_emoji_btn(
            "➕",
            f"New tab in {item.workspace.name}",
            self,
        )
        self.add_tab_btn.clicked.connect(
            lambda: self.new_tab_requested.emit(self.workspace.id)
        )

        header.addWidget(title_lbl)
        header.addWidget(count_lbl)
        header.addStretch(1)
        header.addWidget(self.hibernate_btn)
        header.addWidget(self.add_tab_btn)
        root.addLayout(header)

        if item.favorites:
            fav_row = QHBoxLayout()
            fav_row.setContentsMargins(0, 0, 0, 0)
            fav_row.setSpacing(6)
            for fav in item.favorites:
                chip = QPushButton(self)
                _configure_favorite_chip(chip, fav)
                chip.clicked.connect(
                    lambda _c=False, wid=self.workspace.id, u=fav.url: self.favorite_clicked.emit(
                        wid, u
                    )
                )
                fav_row.addWidget(chip)
            fav_row.addStretch(1)
            root.addLayout(fav_row)

        self._cards_container = QWidget(self)
        self._cards_layout = QVBoxLayout(self._cards_container)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(6)

        self._cards: list[TabCard] = []
        for tab in item.tabs:
            thumb_bytes = thumbnail_provider(tab.id) if thumbnail_provider is not None else None
            audio_state = (
                audio_state_provider(tab.id) if audio_state_provider is not None else (False, False)
            )
            card = TabCard(
                tab,
                self._cards_container,
                thumb_bytes=thumb_bytes,
                audio_state=audio_state,
            )
            card.activated.connect(self.tab_activated)
            card.close_requested.connect(self.tab_closed)
            card.mute_toggled.connect(self.tab_mute_toggled)
            self._cards_layout.addWidget(card)
            self._cards.append(card)
        self._cards_layout.addStretch(1)

        root.addWidget(self._cards_container, stretch=1)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat(MIME_TAB_ID):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasFormat(MIME_TAB_ID):
            super().dropEvent(event)
            return
        raw = bytes(event.mimeData().data(MIME_TAB_ID)).decode("utf-8").strip()
        try:
            tab_id = int(raw)
        except ValueError:
            return

        drop_y = self._cards_container.mapFrom(self, event.position().toPoint()).y()
        target_idx = len(self._cards)
        for idx, card in enumerate(self._cards):
            mid_y = card.y() + (card.height() // 2)
            if drop_y < mid_y:
                target_idx = idx
                break
        event.acceptProposedAction()
        self.tab_dropped.emit(tab_id, self.workspace.id, target_idx)


class EphemeralTaskCard(QFrame):
    """Dashed neon card representing an ephemeral task workspace in the shelf."""

    open_requested = Signal(int)
    promote_requested = Signal(int)
    archive_requested = Signal(int)

    def __init__(self, item: WorkspaceOverviewItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.workspace = item.workspace
        self.setObjectName("EphemeralCard")
        self.setFixedWidth(250)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        name_btn = QPushButton(f"⚡ {item.workspace.name}", self)
        name_btn.setProperty("class", "FavoriteChip")
        name_btn.setToolTip("Open ephemeral task workspace")
        name_btn.clicked.connect(lambda: self.open_requested.emit(self.workspace.id))

        self.promote_btn = _make_emoji_btn(
            "📌",
            "Promote ephemeral task to persistent workspace",
            self,
            object_name="PromoteEphemeralBtn",
        )
        self.promote_btn.clicked.connect(
            lambda: self.promote_requested.emit(self.workspace.id)
        )

        self.archive_btn = _make_emoji_btn(
            "🗄️",
            "Archive task tabs into archived_missions",
            self,
            object_name="ArchiveEphemeralBtn",
        )
        self.archive_btn.clicked.connect(
            lambda: self.archive_requested.emit(self.workspace.id)
        )

        top.addWidget(name_btn, stretch=1)
        top.addWidget(self.promote_btn)
        top.addWidget(self.archive_btn)
        layout.addLayout(top)

        summary = ", ".join(t.title for t in item.tabs[:2]) if item.tabs else "Empty task"
        if len(item.tabs) > 2:
            summary += f" (+{len(item.tabs) - 2})"
        tabs_lbl = QLabel(summary, self)
        tabs_lbl.setProperty("class", "MutedLabel")
        tabs_lbl.setWordWrap(True)
        layout.addWidget(tabs_lbl)


class OverviewPage(QWidget):
    """Native PySide6 4-zone Workspaces & Tabs Overview Page."""

    focus_requested = Signal()
    tab_selected = Signal(int, int)
    workspace_selected = Signal(int)
    favorite_open_requested = Signal(object, str)
    new_tab_requested = Signal(int)
    close_tab_requested = Signal(int)
    mute_tab_requested = Signal(int)
    hibernate_toggled = Signal(int)
    new_ephemeral_requested = Signal()
    new_workspace_requested = Signal(str)
    promote_ephemeral_requested = Signal(int)
    archive_ephemeral_requested = Signal(int)
    memory_result_selected = Signal(str, str)

    def __init__(
        self,
        service: BrowserService,
        parent: QWidget | None = None,
        *,
        web_memory_service: WebMemoryService | None = None,
        thumbnail_provider: Callable[[int], bytes | None] | None = None,
        audio_state_provider: Callable[[int], tuple[bool, bool]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.web_memory_service = web_memory_service
        self.thumbnail_provider = thumbnail_provider
        self.audio_state_provider = audio_state_provider
        self.setObjectName("OverviewPage")
        self._shelf_collapsed: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 36, 18, 16)
        root.setSpacing(12)

        # Zone 1: Command & Filter Bar
        cmd_bar = QFrame(self)
        cmd_bar.setObjectName("OverviewCommandBar")
        cmd_layout = QHBoxLayout(cmd_bar)
        cmd_layout.setContentsMargins(12, 8, 12, 8)
        cmd_layout.setSpacing(8)

        self.filter_input = QLineEdit(cmd_bar)
        self.filter_input.setObjectName("OverviewFilterInput")
        self.filter_input.setPlaceholderText(
            "Filter workspaces, tabs, or favorites..."
        )
        self.filter_input.textChanged.connect(self.refresh)

        self.new_task_btn = QPushButton("⚡ + Task", cmd_bar)
        self.new_task_btn.setObjectName("NewTaskBtn")
        self.new_task_btn.setProperty("class", "ActionPillBtn")
        self.new_task_btn.setToolTip("Create ephemeral task workspace (Alt+N)")
        self.new_task_btn.clicked.connect(self.new_ephemeral_requested)

        self.new_ws_btn = QPushButton("+ Workspace", cmd_bar)
        self.new_ws_btn.setProperty("class", "ActionPillBtn")
        self.new_ws_btn.setToolTip("Create a new persistent workspace")
        self.new_ws_btn.clicked.connect(self._prompt_new_workspace)

        self.back_focus_btn = QPushButton("← Focus", cmd_bar)
        self.back_focus_btn.setProperty("class", "ActionPillBtn")
        self.back_focus_btn.setToolTip("Return to Focus Canvas (Alt+O / Esc)")
        self.back_focus_btn.clicked.connect(self.focus_requested)

        cmd_layout.addWidget(self.filter_input, stretch=1)
        cmd_layout.addWidget(self.new_task_btn)
        cmd_layout.addWidget(self.new_ws_btn)
        cmd_layout.addWidget(self.back_focus_btn)
        root.addWidget(cmd_bar)

        # Zone 2: Global Favorites Dock
        self._global_fav_dock = QFrame(self)
        self._global_fav_dock.setObjectName("GlobalFavoritesDock")
        self._global_fav_layout = QHBoxLayout(self._global_fav_dock)
        self._global_fav_layout.setContentsMargins(12, 8, 12, 8)
        self._global_fav_layout.setSpacing(8)
        root.addWidget(self._global_fav_dock)

        # Zone 3: Persistent Workspace Columns (horizontal scroll area)
        self._columns_scroll = QScrollArea(self)
        self._columns_scroll.setWidgetResizable(True)
        self._columns_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._columns_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._columns_host = QWidget(self._columns_scroll)
        self._columns_layout = QHBoxLayout(self._columns_host)
        self._columns_layout.setContentsMargins(0, 0, 0, 0)
        self._columns_layout.setSpacing(12)
        self._columns_scroll.setWidget(self._columns_host)
        root.addWidget(self._columns_scroll, stretch=1)

        # Secondary Search Section: Web Memory Matches (visible while filtering)
        self._memory_section = QFrame(self)
        self._memory_section.setObjectName("OverviewMemorySection")
        mem_root = QVBoxLayout(self._memory_section)
        mem_root.setContentsMargins(12, 8, 12, 8)
        mem_root.setSpacing(6)
        self._memory_header = QLabel("🧠 Web Memory Matches", self._memory_section)
        self._memory_header.setProperty("class", "SectionTitle")
        mem_root.addWidget(self._memory_header)

        self._memory_list = QWidget(self._memory_section)
        self._memory_list_layout = QHBoxLayout(self._memory_list)
        self._memory_list_layout.setContentsMargins(0, 0, 0, 0)
        self._memory_list_layout.setSpacing(8)
        mem_root.addWidget(self._memory_list)
        self._memory_section.hide()
        root.addWidget(self._memory_section)

        # Zone 4: Collapsible Ephemeral Task Shelf
        self._ephemeral_shelf = QFrame(self)
        self._ephemeral_shelf.setObjectName("EphemeralShelf")
        shelf_root = QVBoxLayout(self._ephemeral_shelf)
        shelf_root.setContentsMargins(12, 8, 12, 10)
        shelf_root.setSpacing(8)

        shelf_header = QHBoxLayout()
        self._shelf_toggle_btn = QPushButton("▾ Ephemeral Tasks (0)", self._ephemeral_shelf)
        self._shelf_toggle_btn.setProperty("class", "FavoriteChip")
        self._shelf_toggle_btn.setToolTip("Collapse or expand Ephemeral Task Shelf")
        self._shelf_toggle_btn.clicked.connect(self._toggle_shelf)
        shelf_header.addWidget(self._shelf_toggle_btn)
        shelf_header.addStretch(1)
        shelf_root.addLayout(shelf_header)

        self._shelf_body = QWidget(self._ephemeral_shelf)
        self._shelf_body_layout = QHBoxLayout(self._shelf_body)
        self._shelf_body_layout.setContentsMargins(0, 0, 0, 0)
        self._shelf_body_layout.setSpacing(10)
        shelf_root.addWidget(self._shelf_body)
        root.addWidget(self._ephemeral_shelf)

        self.refresh()

    def focus_filter(self) -> None:
        """Auto-focus the Command & Filter Bar when entering Overview."""
        self.filter_input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.filter_input.selectAll()

    def _toggle_shelf(self) -> None:
        self._shelf_collapsed = not self._shelf_collapsed
        self._shelf_body.setVisible(not self._shelf_collapsed)
        self._update_shelf_header_count(len(self._last_ephemeral_count))

    def _update_shelf_header_count(self, count: int) -> None:
        arrow = "▸" if self._shelf_collapsed else "▾"
        self._shelf_toggle_btn.setText(f"{arrow} Ephemeral Tasks ({count})")

    def _prompt_new_workspace(self) -> None:
        name, ok = QInputDialog.getText(self, "New Workspace", "Workspace name:")
        if ok and name.strip():
            self.new_workspace_requested.emit(name.strip())

    def _clear_layout(self, layout) -> None:  # noqa: ANN001
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def refresh(self) -> None:
        """Reload and render all 4 zones using the active filter query."""
        result = self.service.filter_overview(self.filter_input.text())

        # Zone 2: Global Favorites
        self._clear_layout(self._global_fav_layout)
        lbl = QLabel("Favorites", self._global_fav_dock)
        lbl.setProperty("class", "MutedLabel")
        self._global_fav_layout.addWidget(lbl)
        for fav in result.global_favorites:
            chip = QPushButton(self._global_fav_dock)
            _configure_favorite_chip(chip, fav)
            chip.clicked.connect(
                lambda _c=False, u=fav.url: self.favorite_open_requested.emit(None, u)
            )
            self._global_fav_layout.addWidget(chip)
        self._global_fav_layout.addStretch(1)

        # Zone 3: Persistent Workspace Columns
        self._clear_layout(self._columns_layout)
        for item in result.persistent_workspaces:
            col = WorkspaceColumn(
                item,
                self._columns_host,
                thumbnail_provider=self.thumbnail_provider,
                audio_state_provider=self.audio_state_provider,
            )
            col.tab_activated.connect(self.tab_selected)
            col.tab_closed.connect(self.close_tab_requested)
            col.tab_mute_toggled.connect(self.mute_tab_requested)
            col.tab_dropped.connect(self._handle_tab_drop)
            col.new_tab_requested.connect(self.new_tab_requested)
            col.hibernate_toggled.connect(self.hibernate_toggled)
            col.favorite_clicked.connect(
                lambda wid, url: self.favorite_open_requested.emit(wid, url)
            )
            self._columns_layout.addWidget(col)
        self._columns_layout.addStretch(1)

        # Zone 4: Ephemeral Task Shelf
        self._clear_layout(self._shelf_body_layout)
        self._last_ephemeral_count = result.ephemeral_workspaces
        self._update_shelf_header_count(len(result.ephemeral_workspaces))
        for item in result.ephemeral_workspaces:
            card = EphemeralTaskCard(item, self._shelf_body)
            card.open_requested.connect(self.workspace_selected)
            card.promote_requested.connect(self.promote_ephemeral_requested)
            card.archive_requested.connect(self.archive_ephemeral_requested)
            self._shelf_body_layout.addWidget(card)
        if not result.ephemeral_workspaces:
            empty_lbl = QLabel("No active ephemeral tasks — press Alt+N or '+ Task' to spin one up.", self._shelf_body)
            empty_lbl.setProperty("class", "MutedLabel")
            self._shelf_body_layout.addWidget(empty_lbl)
        self._shelf_body_layout.addStretch(1)
        self._shelf_body.setVisible(not self._shelf_collapsed)

        # Secondary Web Memory search section
        self._refresh_memory_section(self.filter_input.text())

    def _refresh_memory_section(self, raw_query: str) -> None:
        self._clear_layout(self._memory_list_layout)
        q = raw_query.strip()
        if not q or self.web_memory_service is None:
            self._memory_section.hide()
            return
        hits: list[WebMemoryHit] = self.web_memory_service.search_fts_only(q, limit=6)
        if not hits:
            self._memory_section.hide()
            return

        self._memory_header.setText(f"🧠 Web Memory Matches ({len(hits)})")
        for hit in hits:
            label = hit.title if len(hit.title) <= 28 else hit.title[:25] + "..."
            btn = QPushButton(f"🧠 {label} · {hit.domain}", self._memory_list)
            btn.setProperty("class", "FavoriteChip")
            btn.setToolTip(f"{hit.title}\n{hit.url}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, u=hit.url, t=hit.title: self.memory_result_selected.emit(u, t)
            )
            self._memory_list_layout.addWidget(btn)
        self._memory_list_layout.addStretch(1)
        self._memory_section.show()

    def _handle_tab_drop(self, tab_id: int, target_ws_id: int, target_idx: int) -> None:
        self.service.move_tab(tab_id, target_ws_id, target_idx)
        self.refresh()
