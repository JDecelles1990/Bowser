"""Frameless Dark Neon Glass MainWindow coordinating Focus Canvas, Overlays, and Overview."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from src import BRAND_DISPLAY
from src.core.command_palette import PaletteItem
from src.core.hover import EdgeHoverController, middle_right_zone, top_center_zone
from src.core.models import CaptureArtifact, Workspace
from src.core.ollama_actions import get_action_spec, list_action_specs
from src.core.shortcuts import ShortcutRegistry
from src.core.uri_router import OpenUrlRequest
from src.core.viewport import (
    ViewportFactory,
    ViewportProtocol,
    extract_hostname,
    normalize_url_input,
)
from src.repositories.redaction_repo import RedactionRepository
from src.repositories.shield_repo import ShieldRepository
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.browser_service import BrowserService
from src.services.capture_service import CaptureService, format_markdown_citation
from src.services.handoff_service import HandoffService
from src.services.ipc_bridge import BowserSingleInstance, register_bowser_protocol
from src.services.ollama_client import ActionExecutionResult, OllamaClient, OllamaHealthStatus
from src.services.ollama_worker import OllamaWorkerManager
from src.services.profile_manager import ProfileManager
from src.services.shield_service import ShieldService
from src.services.web_memory_service import EmbeddingWorker, WebMemoryService
from src.services.windows_integration import is_windows_startup_enabled, set_windows_startup
from src.ui.ai_popover import AIPopover
from src.ui.capture_popover import CapturePopover
from src.ui.command_palette import CommandPalette
from src.ui.frameless_win32 import (
    bring_window_to_front,
    is_hotkey_native_event,
    process_native_event,
    register_global_hotkey,
    unregister_global_hotkey,
)
from src.ui.overlays import (
    EdgeGlowNub,
    RightSideAppPopover,
    ShieldBlockedToast,
    SpotlightUrlBar,
    TopGlassPill,
    WorkspaceToast,
)
from src.ui.overview_page import OverviewPage
from src.ui.side_pane import SidePane
from src.ui.theme import build_stylesheet, clamp_rect_to_screen
from src.ui.tray_icon import BowserTrayIcon, create_bowser_icon
from src.ui.web_memory_drawer import WebMemoryDrawer


def _monotonic_ms() -> float:
    return time.monotonic() * 1000.0


class MainWindow(QMainWindow):
    """Chromeless Dark Neon Glass desktop shell for Bowser."""

    def __init__(
        self,
        *,
        service: BrowserService,
        shortcut_registry: ShortcutRegistry,
        viewport_factory: ViewportFactory,
        profile_manager: ProfileManager | None = None,
        shield_service: ShieldService | None = None,
        web_memory_service: WebMemoryService | None = None,
        ollama_client: OllamaClient | None = None,
        data_dir: Path | None = None,
        capture_service: CaptureService | None = None,
        handoff_service: HandoffService | None = None,
        ipc_server: BowserSingleInstance | None = None,
        auto_probe_ollama: bool = False,
        capture_debounce_ms: int = 1500,
        enable_tray_icon: bool = False,
        enable_global_hotkey: bool = False,
        startup_enabled: bool = False,
        clock_ms: Callable[[], float] = _monotonic_ms,
        start_in_overview: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.shortcut_registry = shortcut_registry
        self.viewport_factory = viewport_factory
        self.profile_manager = profile_manager
        self.data_dir = (data_dir or service.repo.db.db_path.parent).resolve()
        self.shield_service = shield_service or ShieldService(ShieldRepository(service.repo.db))
        self.ollama_client = ollama_client
        self.web_memory_service = web_memory_service or WebMemoryService(
            WebMemoryRepository(service.repo.db),
            ollama_client=ollama_client,
        )
        self.capture_service = capture_service or CaptureService(
            RedactionRepository(service.repo.db),
            self.data_dir,
        )
        self.handoff_service = handoff_service or HandoffService(self.data_dir)
        self.ipc_server = ipc_server
        self._capture_debounce_ms = max(0, int(capture_debounce_ms))
        self._clock_ms = clock_ms
        self._split_view_enabled: bool = False
        self._ollama_online: bool = False
        self._capture_timers: dict[int, QTimer] = {}
        self._ai_dispatch_seq: int = 0
        self._last_ai_action_id: str = "summarize_page"
        self._last_ai_selected_text: str | None = None
        self._pending_memory_query: str = ""
        self._latest_capture: CaptureArtifact | None = None
        self._force_quit: bool = False
        self._hotkey_registered: bool = False
        self._tray_hint_shown: bool = False
        self.tray_icon: BowserTrayIcon | None = None

        self.setWindowTitle(BRAND_DISPLAY)
        self.setWindowIcon(create_bowser_icon(64))
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

        # Track viewports keyed by tab.id so hibernation and shutdown dispose cleanly.
        self._tab_viewports: dict[int, ViewportProtocol] = {}
        self._active_workspace_id: int = self._resolve_initial_workspace_id()

        # Root container with dynamic 2px glowing ambient border.
        self._root_frame = QFrame(self)
        self._root_frame.setObjectName("BowserRootFrame")
        self.setCentralWidget(self._root_frame)

        root_layout = QVBoxLayout(self._root_frame)
        root_layout.setContentsMargins(2, 2, 2, 2)
        root_layout.setSpacing(0)

        self.stack = QStackedWidget(self._root_frame)
        root_layout.addWidget(self.stack)

        # Index 0: Focus Canvas (QSplitter: Main Viewport Host + Docked SidePane)
        self.focus_canvas = QWidget(self.stack)
        self.focus_canvas.setObjectName("FocusCanvas")
        focus_layout = QHBoxLayout(self.focus_canvas)
        focus_layout.setContentsMargins(0, 0, 0, 0)
        focus_layout.setSpacing(0)

        self.focus_splitter = QSplitter(Qt.Orientation.Horizontal, self.focus_canvas)
        focus_layout.addWidget(self.focus_splitter)

        self._viewport_host = QFrame(self.focus_splitter)
        self._viewport_stack = QStackedWidget(self._viewport_host)
        vp_host_layout = QVBoxLayout(self._viewport_host)
        vp_host_layout.setContentsMargins(0, 0, 0, 0)
        vp_host_layout.setSpacing(0)
        vp_host_layout.addWidget(self._viewport_stack)

        self.side_pane = SidePane(self.viewport_factory, parent=self.focus_splitter)
        self.side_pane.hide()
        self.focus_splitter.addWidget(self._viewport_host)
        self.focus_splitter.addWidget(self.side_pane)
        self.focus_splitter.setStretchFactor(0, 3)
        self.focus_splitter.setStretchFactor(1, 1)

        # Index 1: Workspaces & Tabs Overview Page
        self.overview_page = OverviewPage(
            self.service,
            self.stack,
            web_memory_service=self.web_memory_service,
        )

        self.stack.addWidget(self.focus_canvas)
        self.stack.addWidget(self.overview_page)

        # Direct-child Overlays raised above QStackedWidget (never reflowing webpages).
        self.top_nub = EdgeGlowNub("top", self)
        self.right_nub = EdgeGlowNub("right", self)
        self.top_pill = TopGlassPill(self)
        self.top_pill.hide()
        self.right_popover = RightSideAppPopover(self)
        self.right_popover.hide()
        self.spotlight = SpotlightUrlBar(self)
        self.spotlight.hide()
        self.toast = WorkspaceToast(self)
        self.toast.hide()
        self.shield_toast = ShieldBlockedToast(self)
        self.shield_toast.hide()
        self.web_memory_drawer = WebMemoryDrawer(self)
        self.web_memory_drawer.hide()
        self.ai_popover = AIPopover(self)
        self.ai_popover.hide()
        self.capture_popover = CapturePopover(self)
        self.capture_popover.hide()
        self.command_palette = CommandPalette(self)
        self.command_palette.hide()

        # Background Ollama workers (off-thread inference & embeddings)
        self.ollama_workers = (
            OllamaWorkerManager(self.ollama_client, parent=self)
            if self.ollama_client is not None
            else None
        )
        self.embedding_worker = (
            EmbeddingWorker(self.ollama_client, parent=self)
            if self.ollama_client is not None
            else None
        )
        self._memory_embed_timer = QTimer(self)
        self._memory_embed_timer.setSingleShot(True)
        self._memory_embed_timer.setInterval(120)
        self._memory_embed_timer.timeout.connect(self._trigger_semantic_memory_rerank)

        # Edge-hover controllers + single timer active only while transitioning.
        self.top_hover = EdgeHoverController(top_center_zone())
        self.right_hover = EdgeHoverController(middle_right_zone())
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(25)
        self._hover_timer.timeout.connect(self._on_hover_tick)

        self._wire_signals()
        self._apply_initial_geometry()
        self._refresh_side_apps_popover()
        self._sync_active_workspace_ui(show_toast=False)

        if auto_probe_ollama and self.ollama_workers is not None:
            self.ollama_workers.probe_health_async()

        if start_in_overview:
            self.set_overview_visible(True)
        else:
            self.set_overview_visible(False)

        if enable_tray_icon and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = BowserTrayIcon(startup_enabled=startup_enabled, parent=self)
            self.tray_icon.toggle_window_requested.connect(self.toggle_window_visibility)
            self.tray_icon.overview_requested.connect(self._on_tray_overview_requested)
            self.tray_icon.command_palette_requested.connect(self._on_tray_palette_requested)
            self.tray_icon.startup_toggled.connect(self._on_startup_toggled)
            self.tray_icon.quit_requested.connect(self.quit_application)
            self.tray_icon.show()

        if enable_global_hotkey:
            self._hotkey_registered = register_global_hotkey(int(self.winId()))

        self._reposition_overlays()

    def _resolve_initial_workspace_id(self) -> int:
        workspaces = self.service.list_workspaces("persistent")
        if not workspaces:
            workspaces = self.service.list_workspaces()
        if not workspaces:
            ws = self.service.create_persistent_workspace("Work", "#00E5FF")
            return ws.id
        return workspaces[0].id

    def _apply_initial_geometry(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            desired = QRect(
                avail.x() + max(0, (avail.width() - 1280) // 2),
                avail.y() + max(0, (avail.height() - 820) // 2),
                min(1280, avail.width()),
                min(820, avail.height()),
            )
            clamped = clamp_rect_to_screen(desired, avail)
            self.setGeometry(clamped)
        else:
            self.resize(1280, 820)

    def _wire_signals(self) -> None:
        # Top Glass Pill
        self.top_pill.back_requested.connect(lambda: self.handle_action("nav_back"))
        self.top_pill.forward_requested.connect(lambda: self.handle_action("nav_forward"))
        self.top_pill.reload_requested.connect(lambda: self.handle_action("reload_active_tab"))
        self.top_pill.spotlight_requested.connect(lambda: self.handle_action("focus_url_bar"))
        self.top_pill.new_tab_requested.connect(lambda: self.handle_action("new_tab"))
        self.top_pill.overview_requested.connect(lambda: self.handle_action("toggle_overview"))
        self.top_pill.side_pane_requested.connect(lambda: self.handle_action("toggle_side_pane"))
        self.top_pill.shield_requested.connect(
            lambda: self.handle_action("toggle_read_only_shield")
        )
        self.top_pill.web_memory_requested.connect(
            lambda: self.handle_action("toggle_web_memory")
        )
        self.top_pill.ai_popover_requested.connect(
            lambda: self.handle_action("toggle_ai_popover")
        )
        self.top_pill.capture_requested.connect(
            lambda: self.handle_action("capture_sanitized_evidence")
        )
        self.top_pill.passthrough_requested.connect(lambda: self.handle_action("toggle_passthrough"))
        self.top_pill.minimize_requested.connect(self.showMinimized)
        self.top_pill.maximize_requested.connect(self._toggle_maximize)
        self.top_pill.close_requested.connect(self.close)

        # Right Side-App Popover
        self.right_popover.side_app_selected.connect(self.open_side_app)
        self.right_popover.pin_current_tab_requested.connect(self.pin_current_tab_as_side_app)

        # Side Pane
        self.side_pane.mode_toggled.connect(self.toggle_side_app_mode)
        self.side_pane.dock_toggled.connect(self._on_side_pane_dock_toggled)
        self.side_pane.open_in_tab_requested.connect(self._open_url_from_side_pane)

        # Spotlight
        self.spotlight.url_submitted.connect(self._on_spotlight_submitted)

        # Overview Page
        self.overview_page.focus_requested.connect(lambda: self.set_overview_visible(False))
        self.overview_page.tab_selected.connect(self._on_overview_tab_selected)
        self.overview_page.workspace_selected.connect(self._on_overview_workspace_selected)
        self.overview_page.favorite_open_requested.connect(self._on_overview_favorite_open)
        self.overview_page.new_tab_requested.connect(self._on_overview_new_tab)
        self.overview_page.close_tab_requested.connect(self._on_overview_close_tab)
        self.overview_page.hibernate_toggled.connect(self._on_overview_hibernate_toggle)
        self.overview_page.new_ephemeral_requested.connect(
            lambda: self.handle_action("new_ephemeral_workspace")
        )
        self.overview_page.new_workspace_requested.connect(self._on_overview_new_workspace)
        self.overview_page.promote_ephemeral_requested.connect(self._on_overview_promote)
        self.overview_page.archive_ephemeral_requested.connect(self._on_overview_archive)
        self.overview_page.memory_result_selected.connect(self._on_memory_result_selected)

        # Shield Blocked Toast
        self.shield_toast.allow_once_requested.connect(self._on_shield_allow_once)
        self.shield_toast.unshield_requested.connect(self._on_shield_unshield_domain)

        # Web Memory Drawer
        self.web_memory_drawer.query_changed.connect(self._on_memory_query_changed)
        self.web_memory_drawer.result_selected.connect(self._on_memory_result_selected)

        # AI Popover
        self.ai_popover.action_requested.connect(self._on_ai_popover_action_requested)
        self.ai_popover.rerun_requested.connect(self._on_ai_rerun_requested)

        # Capture Popover
        self.capture_popover.copy_jpeg_requested.connect(self._on_capture_copy_jpeg)
        self.capture_popover.copy_markdown_requested.connect(self._on_capture_copy_markdown)
        self.capture_popover.save_requested.connect(self._on_capture_save)
        self.capture_popover.toggle_redaction_requested.connect(
            lambda redacted: self.capture_sanitized_evidence(redacted=redacted)
        )

        # Unified Command Palette
        self.command_palette.item_executed.connect(self._on_palette_item_executed)

        # Single-Instance IPC
        if self.ipc_server is not None:
            self.ipc_server.open_request_received.connect(self.open_external_request)

        # Ollama Workers & Embedding Worker
        if self.ollama_workers is not None:
            self.ollama_workers.health_updated.connect(self._on_ollama_health_updated)
            self.ollama_workers.action_completed.connect(self._on_ollama_action_completed)
            self.ollama_workers.action_failed.connect(self._on_ollama_action_failed)
            self.ollama_workers.query_embedded.connect(self._on_memory_query_embedded)
        if self.embedding_worker is not None:
            self.embedding_worker.embedding_ready.connect(self._on_embedding_ready)

    # ------------------------------------------------------------------
    # Active Workspace & Viewport Lifecycle
    # ------------------------------------------------------------------

    @property
    def active_workspace_id(self) -> int:
        return self._active_workspace_id

    def active_workspace(self) -> Workspace:
        ws = self.service.get_workspace(self._active_workspace_id)
        if ws is None:
            self._active_workspace_id = self._resolve_initial_workspace_id()
            ws = self.service.get_workspace(self._active_workspace_id)
        assert ws is not None
        return ws

    def active_viewport(self) -> ViewportProtocol | None:
        tab = self.service.get_active_tab(self._active_workspace_id)
        if tab is None:
            return None
        return self._tab_viewports.get(tab.id)

    def _ensure_tab_viewport(self, ws: Workspace, tab_id: int, url: str) -> ViewportProtocol:
        vp = self._tab_viewports.get(tab_id)
        if vp is None:
            vp = self.viewport_factory(ws.profile_key, ws.kind == "ephemeral", "desktop")
            vp.set_callbacks(
                on_url_changed=lambda new_url, tid=tab_id: self._on_viewport_url_changed(
                    tid, new_url
                ),
                on_title_changed=lambda new_title, tid=tab_id: self._on_viewport_title_changed(
                    tid, new_title
                ),
                on_load_finished=lambda ok, tid=tab_id: self._on_viewport_load_finished(tid, ok),
                on_ai_action_requested=self.on_ai_action_requested,
            )
            self._tab_viewports[tab_id] = vp
            self._viewport_stack.addWidget(vp.widget())
            vp.load_url(url)
        return vp

    def _dispose_tab_viewport(self, tab_id: int) -> None:
        timer = self._capture_timers.pop(tab_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        vp = self._tab_viewports.pop(tab_id, None)
        if vp is not None:
            widget = vp.widget()
            self._viewport_stack.removeWidget(widget)
            vp.dispose()

    def _dispose_workspace_viewports(self, workspace_id: int) -> None:
        for tab in self.service.list_tabs(workspace_id):
            self._dispose_tab_viewport(tab.id)

    def _on_viewport_url_changed(self, tab_id: int, new_url: str) -> None:
        self.service.update_tab_navigation(tab_id, url=new_url)
        self._update_top_pill_context()

    def _on_viewport_title_changed(self, tab_id: int, new_title: str) -> None:
        self.service.update_tab_navigation(tab_id, title=new_title)

    def _on_viewport_load_finished(self, tab_id: int, ok: bool) -> None:
        if not ok:
            return
        timer = self._capture_timers.get(tab_id)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda tid=tab_id: self._capture_tab_memory(tid))
            self._capture_timers[tab_id] = timer
        timer.start(self._capture_debounce_ms)

    def _capture_tab_memory(self, tab_id: int) -> None:
        vp = self._tab_viewports.get(tab_id)
        tab = self.service.repo.get_tab(tab_id)
        if vp is None or tab is None:
            return
        ws = self.service.get_workspace(tab.workspace_id)
        if ws is None:
            return
        url = vp.current_url() or tab.url
        title = vp.title() or tab.title
        is_ephemeral = ws.kind == "ephemeral"
        excluded, _reason = self.web_memory_service.is_excluded(url, is_ephemeral=is_ephemeral)
        if excluded:
            return

        def _on_text(raw_text: str) -> None:
            res = self.web_memory_service.capture_page(
                url=url,
                title=title,
                raw_text=raw_text,
                workspace_id=ws.id,
                is_ephemeral=is_ephemeral,
            )
            if (
                res.needs_embedding
                and res.entry is not None
                and self.embedding_worker is not None
                and self._ollama_online
            ):
                self.embedding_worker.enqueue(
                    res.entry.id,
                    res.entry.content_sha256,
                    res.entry.title,
                    res.entry.content_text,
                )

        vp.extract_page_text(_on_text)

    def _sync_active_workspace_ui(self, *, show_toast: bool) -> None:
        ws = self.active_workspace()
        self._apply_accent_stylesheet(ws.accent_hex)

        tab = self.service.get_active_tab(ws.id)
        if tab is None:
            tab = self.service.open_tab(ws.id, "about:blank", f"{ws.name} — New Tab")

        vp = self._ensure_tab_viewport(ws, tab.id, tab.url)
        self._viewport_stack.setCurrentWidget(vp.widget())
        self._update_top_pill_context()

        if show_toast:
            self._show_toast(ws.name, ws.accent_hex)

    def _apply_accent_stylesheet(self, accent_hex: str) -> None:
        app = QApplication.instance()
        qss = build_stylesheet(accent_hex)
        if app is not None and isinstance(app, QApplication):
            app.setStyleSheet(qss)
        else:
            self.setStyleSheet(qss)

    def _update_top_pill_context(self) -> None:
        ws = self.active_workspace()
        tab = self.service.get_active_tab(ws.id)
        vp = self.active_viewport()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        host = extract_hostname(url)
        shielded = self.shield_service.is_shielded(host) if host else False
        blocked_count = self.shield_toast.blocked_count_for(host) if host else 0
        self.top_pill.set_context(
            workspace_name=ws.name,
            url=url,
            passthrough_enabled=self.shortcut_registry.passthrough_enabled,
            can_back=vp.can_go_back() if vp is not None else False,
            can_forward=vp.can_go_forward() if vp is not None else False,
            shielded=shielded,
            blocked_count=blocked_count,
            ollama_online=self._ollama_online,
        )
        self.top_pill.adjustSize()
        self._reposition_overlays()

    def _show_toast(self, text: str, accent_hex: str | None = None) -> None:
        ws = self.active_workspace()
        self.toast.show_message(text, accent_hex or ws.accent_hex, duration_ms=1000)
        self._reposition_overlays()

    # ------------------------------------------------------------------
    # Shortcut Actions
    # ------------------------------------------------------------------

    def handle_action(self, action: str) -> None:
        """Dispatch a resolved ShortcutRegistry action."""
        if action == "focus_url_bar":
            ws = self.active_workspace()
            vp = self.active_viewport()
            current_url = vp.current_url() if vp is not None else "about:blank"
            self.spotlight.open_with_url(ws.name, current_url)
            self._reposition_overlays()
            return

        if action == "new_tab":
            ws = self.active_workspace()
            self.service.open_tab(ws.id, "about:blank", "New Tab")
            self.set_overview_visible(False)
            self._sync_active_workspace_ui(show_toast=False)
            self.spotlight.open_with_url(ws.name, "about:blank")
            self._reposition_overlays()
            return

        if action == "close_tab":
            tab = self.service.get_active_tab(self._active_workspace_id)
            if tab is not None:
                self._dispose_tab_viewport(tab.id)
                self.service.close_tab(tab.id)
            self._sync_active_workspace_ui(show_toast=False)
            if self.stack.currentIndex() == 1:
                self.overview_page.refresh()
            return

        if action == "reopen_closed_tab":
            reopened = self.service.reopen_closed_tab(self._active_workspace_id)
            if reopened is not None:
                self._active_workspace_id = reopened.workspace_id
                self._sync_active_workspace_ui(show_toast=False)
                if self.stack.currentIndex() == 1:
                    self.overview_page.refresh()
            return

        if action == "reload_active_tab":
            vp = self.active_viewport()
            if vp is not None:
                vp.reload()
            return

        if action == "nav_back":
            vp = self.active_viewport()
            if vp is not None and vp.can_go_back():
                vp.go_back()
                self._update_top_pill_context()
            return

        if action == "nav_forward":
            vp = self.active_viewport()
            if vp is not None and vp.can_go_forward():
                vp.go_forward()
                self._update_top_pill_context()
            return

        if action == "next_tab":
            self.service.cycle_tab(self._active_workspace_id, +1)
            self._sync_active_workspace_ui(show_toast=False)
            return

        if action == "prev_tab":
            self.service.cycle_tab(self._active_workspace_id, -1)
            self._sync_active_workspace_ui(show_toast=False)
            return

        if action.startswith("jump_tab_"):
            idx = int(action.rsplit("_", 1)[-1])
            if self.service.jump_to_tab_index(self._active_workspace_id, idx) is not None:
                self._sync_active_workspace_ui(show_toast=False)
            return

        if action == "toggle_overview":
            self.set_overview_visible(self.stack.currentIndex() == 0)
            return

        if action == "dismiss_overlay":
            if self.command_palette.isVisible():
                self.command_palette.hide()
                return
            if self.capture_popover.isVisible():
                self.capture_popover.hide()
                return
            if self.ai_popover.isVisible():
                self.ai_popover.hide()
                return
            if self.web_memory_drawer.isVisible():
                self.web_memory_drawer.hide()
                return
            if self.spotlight.isVisible():
                self.spotlight.hide()
                return
            if self.shield_toast.isVisible():
                self.shield_toast.hide()
                return
            if self.stack.currentIndex() == 1:
                self.set_overview_visible(False)
                return
            self.top_hover.dismiss(self._clock_ms())
            self.right_hover.dismiss(self._clock_ms())
            self._sync_hover_overlays()
            return

        if action.startswith("switch_workspace_"):
            one_based = int(action.rsplit("_", 1)[-1])
            workspaces = self.service.list_workspaces("persistent")
            if 1 <= one_based <= len(workspaces):
                target = workspaces[one_based - 1]
                self.switch_workspace(target.id, show_toast=True)
            return

        if action == "new_ephemeral_workspace":
            ephemeral = self.service.create_ephemeral_workspace()
            self._active_workspace_id = ephemeral.id
            self.set_overview_visible(False)
            self._sync_active_workspace_ui(show_toast=True)
            return

        if action == "toggle_side_pane":
            self.toggle_side_pane()
            return

        if action == "toggle_split_view":
            self._split_view_enabled = not self._split_view_enabled
            state_label = "Split View ON (Pass 2)" if self._split_view_enabled else "Split View OFF"
            self._show_toast(state_label)
            return

        if action == "hibernate_workspace":
            ws = self.active_workspace()
            self._dispose_workspace_viewports(ws.id)
            self.service.set_workspace_hibernated(ws.id, True)
            self._show_toast(f"{ws.name} Hibernated 🌙", ws.accent_hex)
            if self.stack.currentIndex() == 1:
                self.overview_page.refresh()
            return

        if action == "toggle_passthrough":
            enabled = self.shortcut_registry.toggle_passthrough()
            self._update_top_pill_context()
            self._show_toast(
                "Pass-Through ON (Ctrl+Alt+P to exit)" if enabled else "Pass-Through OFF",
                "#FF4D2E" if enabled else self.active_workspace().accent_hex,
            )
            return

        if action == "toggle_read_only_shield":
            self.toggle_read_only_shield()
            return

        if action == "toggle_web_memory":
            self.toggle_web_memory_drawer()
            return

        if action == "toggle_ai_popover":
            self.toggle_ai_popover()
            return

        if action == "capture_sanitized_evidence":
            self.capture_sanitized_evidence(redacted=True)
            return

        if action == "toggle_command_palette":
            self.toggle_command_palette()
            return

        if action == "toggle_window_visibility":
            self.toggle_window_visibility()
            return

    def switch_workspace(self, workspace_id: int, *, show_toast: bool = True) -> None:
        ws = self.service.get_workspace(workspace_id)
        if ws is None:
            return
        if ws.is_hibernated:
            self.service.set_workspace_hibernated(ws.id, False)
        self._active_workspace_id = ws.id
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=show_toast)

    def set_overview_visible(self, visible: bool) -> None:
        if visible:
            self.overview_page.refresh()
            self.stack.setCurrentIndex(1)
            self.overview_page.focus_filter()
        else:
            self.stack.setCurrentIndex(0)

    # ------------------------------------------------------------------
    # Side-App Popover & Side Pane
    # ------------------------------------------------------------------

    def _refresh_side_apps_popover(self) -> None:
        apps = self.service.list_side_apps()
        active_id = self.side_pane.active_app.id if self.side_pane.active_app else None
        self.right_popover.set_side_apps(apps, active_id=active_id)
        self._reposition_overlays()

    def open_side_app(self, side_app_id: int) -> None:
        app = self.service.get_side_app(side_app_id)
        if app is None:
            return
        self.set_overview_visible(False)
        self.side_pane.load_side_app(app)
        self.side_pane.show()
        if self.side_pane.is_floating:
            self.side_pane.raise_()
        self._refresh_side_apps_popover()
        self._reposition_overlays()

    def toggle_side_pane(self) -> None:
        if self.side_pane.isVisible():
            self.side_pane.hide()
            return
        if self.side_pane.active_app is not None:
            self.set_overview_visible(False)
            self.side_pane.show()
            if self.side_pane.is_floating:
                self.side_pane.raise_()
            self._reposition_overlays()
            return
        apps = self.service.list_side_apps()
        if apps:
            self.open_side_app(apps[0].id)

    def toggle_side_app_mode(self, side_app_id: int) -> None:
        updated = self.service.toggle_side_app_view_mode(side_app_id)
        if updated is None:
            return
        self.side_pane.load_side_app(updated)
        self._refresh_side_apps_popover()
        self._show_toast(
            f"{updated.title}: {updated.view_mode.title()} Mode",
            self.active_workspace().accent_hex,
        )

    def pin_current_tab_as_side_app(self) -> None:
        tab = self.service.get_active_tab(self._active_workspace_id)
        vp = self.active_viewport()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        title = vp.title() if vp is not None else (tab.title if tab else "Pinned App")
        short_title = title[:24] if title else "Pinned App"
        created = self.service.add_side_app(
            title=short_title,
            url=url,
            icon_emoji="📌",
            view_mode="mobile",
        )
        self._refresh_side_apps_popover()
        self.open_side_app(created.id)
        self._show_toast(f"Pinned Side-App: {created.title}")

    def _on_side_pane_dock_toggled(self, floating: bool) -> None:
        was_visible = self.side_pane.isVisible()
        if floating:
            self.side_pane.setParent(self)
            if was_visible:
                self.side_pane.show()
                self.side_pane.raise_()
        else:
            self.focus_splitter.addWidget(self.side_pane)
            self.focus_splitter.setStretchFactor(0, 3)
            self.focus_splitter.setStretchFactor(1, 1)
            self.side_pane.setVisible(was_visible)
        self._reposition_overlays()

    def _open_url_from_side_pane(self, url: str, title: str) -> None:
        ws = self.active_workspace()
        self.service.open_tab(ws.id, url, title)
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=False)

    # ------------------------------------------------------------------
    # Overview & Spotlight Handlers
    # ------------------------------------------------------------------

    def _on_spotlight_submitted(self, raw_query: str) -> None:
        normalized = normalize_url_input(raw_query)
        ws = self.active_workspace()
        tab = self.service.get_active_tab(ws.id)
        if tab is None:
            tab = self.service.open_tab(ws.id, normalized, normalized)
        self.set_overview_visible(False)
        vp = self._ensure_tab_viewport(ws, tab.id, normalized)
        self._viewport_stack.setCurrentWidget(vp.widget())
        vp.load_url(normalized)
        self.service.update_tab_navigation(tab.id, url=normalized)
        self._update_top_pill_context()

    def _on_overview_tab_selected(self, workspace_id: int, tab_id: int) -> None:
        self.service.activate_tab(workspace_id, tab_id)
        self.switch_workspace(workspace_id, show_toast=False)

    def _on_overview_workspace_selected(self, workspace_id: int) -> None:
        self.switch_workspace(workspace_id, show_toast=True)

    def _on_overview_favorite_open(self, workspace_id: object, url: str) -> None:
        target_ws_id = int(workspace_id) if workspace_id is not None else self._active_workspace_id
        self.service.open_tab(target_ws_id, url, url)
        self.switch_workspace(target_ws_id, show_toast=False)

    def _on_overview_new_tab(self, workspace_id: int) -> None:
        self.service.open_tab(workspace_id, "about:blank", "New Tab")
        self.overview_page.refresh()

    def _on_overview_close_tab(self, tab_id: int) -> None:
        self._dispose_tab_viewport(tab_id)
        self.service.close_tab(tab_id)
        self.overview_page.refresh()

    def _on_overview_hibernate_toggle(self, workspace_id: int) -> None:
        ws = self.service.toggle_workspace_hibernated(workspace_id)
        if ws is not None and ws.is_hibernated:
            self._dispose_workspace_viewports(ws.id)
        self.overview_page.refresh()

    def _on_overview_new_workspace(self, name: str) -> None:
        ws = self.service.create_persistent_workspace(name)
        self.overview_page.refresh()
        self._show_toast(f"Created {ws.name}", ws.accent_hex)

    def _on_overview_promote(self, workspace_id: int) -> None:
        self._dispose_workspace_viewports(workspace_id)
        promoted = self.service.promote_ephemeral_workspace(workspace_id)
        self.overview_page.refresh()
        if promoted is not None:
            self._show_toast(f"Promoted {promoted.name}", promoted.accent_hex)

    def _on_overview_archive(self, workspace_id: int) -> None:
        self._dispose_workspace_viewports(workspace_id)
        mission = self.service.archive_ephemeral_workspace(workspace_id)
        if self._active_workspace_id == workspace_id:
            self._active_workspace_id = self._resolve_initial_workspace_id()
            self._sync_active_workspace_ui(show_toast=False)
        self.overview_page.refresh()
        if mission is not None:
            self._show_toast(f"Archived {mission.name}")

    # ------------------------------------------------------------------
    # Pass 2: Read-Only Shield, Web Memory & Ollama AI Handlers
    # ------------------------------------------------------------------

    def toggle_read_only_shield(self) -> None:
        vp = self.active_viewport()
        tab = self.service.get_active_tab(self._active_workspace_id)
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        host = extract_hostname(url)
        if not host:
            self._show_toast("🛡️ Navigate to an http(s) domain first")
            return
        enabled = self.shield_service.toggle_domain(host)
        if not enabled:
            self.shield_toast.reset_counts(host)
        self._update_top_pill_context()
        self._show_toast(
            f"🛡️ Read-Only Shield ON: {host}" if enabled else f"🛡️ Shield OFF: {host}",
            "#10B981" if enabled else self.active_workspace().accent_hex,
        )

    def on_shield_request_blocked(self, hostname: str, method: str, _url: str = "") -> None:
        """Queued slot invoked when BowserUrlRequestInterceptor blocks a mutating request."""
        self.shield_toast.record_blocked(hostname, method)
        self._update_top_pill_context()
        self._reposition_overlays()

    def _on_shield_allow_once(self, hostname: str) -> None:
        self.shield_service.grant_one_shot(hostname, count=1)
        self._show_toast(f"🛡️ Allowed next request on {hostname}", "#F59E0B")

    def _on_shield_unshield_domain(self, hostname: str) -> None:
        self.shield_service.unshield_domain(hostname)
        self.shield_toast.reset_counts(hostname)
        self._update_top_pill_context()
        self._show_toast(f"🛡️ Unshielded {hostname}")

    def toggle_web_memory_drawer(self) -> None:
        if self.web_memory_drawer.isVisible():
            self.web_memory_drawer.hide()
            return
        query = self.web_memory_drawer.search_input.text()
        hits = self.web_memory_service.search_fts_only(query, limit=20)
        self.web_memory_drawer.set_results(hits, "fts5")
        self.web_memory_drawer.open_drawer()
        self._reposition_overlays()
        if query.strip():
            self._pending_memory_query = query.strip()
            self._memory_embed_timer.start()

    def _on_memory_query_changed(self, text: str) -> None:
        hits = self.web_memory_service.search_fts_only(text, limit=20)
        self.web_memory_drawer.set_results(hits, "fts5")
        stripped = text.strip()
        self._pending_memory_query = stripped
        if (
            stripped
            and self.ollama_workers is not None
            and self.web_memory_service.repo.has_any_embeddings()
        ):
            self._memory_embed_timer.start()
        else:
            self._memory_embed_timer.stop()

    def _trigger_semantic_memory_rerank(self) -> None:
        query = self._pending_memory_query
        if not query or self.ollama_workers is None or not self.web_memory_drawer.isVisible():
            return
        if not self.web_memory_service.repo.has_any_embeddings():
            return
        self.ollama_workers.submit_query_embed(query)

    def _on_memory_query_embedded(self, _seq: int, query_vec: object) -> None:
        if not self.web_memory_drawer.isVisible():
            return
        current_query = self.web_memory_drawer.search_input.text().strip()
        if not current_query or current_query != self._pending_memory_query:
            return
        if not isinstance(query_vec, list) or not query_vec:
            return
        hits, mode = self.web_memory_service.fuse_with_query_vector(
            current_query,
            query_vec,
            limit=20,
        )
        self.web_memory_drawer.set_results(hits, mode)

    def _on_memory_result_selected(self, url: str, title: str) -> None:
        ws = self.active_workspace()
        self.service.open_tab(ws.id, url, title or url)
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=False)

    def _on_embedding_ready(self, entry_id: int, expected_sha256: str, blob: bytes) -> None:
        self.web_memory_service.store_embedding_blob(entry_id, expected_sha256, blob)

    def toggle_ai_popover(self) -> None:
        if self.ai_popover.isVisible():
            self.ai_popover.hide()
            return
        self.on_ai_action_requested(self.ai_popover.active_action_id, None)

    def on_ai_action_requested(
        self,
        action_id: str,
        explicit_selected_text: str | None = None,
    ) -> None:
        """Run a local Ollama micro-skill in a QThread without mutating page forms."""
        self._last_ai_action_id = action_id
        self._last_ai_selected_text = explicit_selected_text

        if self.ollama_workers is None:
            self.ai_popover.show_error(
                action_id,
                "Local Ollama client is not configured in this session.",
            )
            self._reposition_overlays()
            return

        spec = get_action_spec(action_id)
        vp = self.active_viewport()
        page_url = vp.current_url() if vp is not None else "about:blank"
        page_title = vp.title() if vp is not None else ""

        self._ai_dispatch_seq += 1
        seq = self._ai_dispatch_seq

        if spec.requires_image:
            self.ai_popover.show_loading(action_id, "viewport capture")
            self._reposition_overlays()
            if vp is None:
                self.ollama_workers.submit_action(
                    spec,
                    "",
                    page_title=page_title,
                    page_url=page_url,
                    image_bytes=None,
                )
                return

            def _on_jpeg(img_bytes: bytes) -> None:
                if seq != self._ai_dispatch_seq or self.ollama_workers is None:
                    return
                vp.extract_page_text(
                    lambda page_txt: self._submit_ai_if_current(
                        seq,
                        spec,
                        explicit_selected_text or page_txt,
                        page_title=page_title,
                        page_url=page_url,
                        image_bytes=img_bytes or None,
                    )
                )

            vp.capture_viewport_jpeg(_on_jpeg)
            return

        if explicit_selected_text and explicit_selected_text.strip():
            self.ai_popover.show_loading(action_id, "selection")
            self._reposition_overlays()
            self.ollama_workers.submit_action(
                spec,
                explicit_selected_text,
                page_title=page_title,
                page_url=page_url,
            )
            return

        self.ai_popover.show_loading(action_id, "page")
        self._reposition_overlays()
        if vp is None:
            self.ollama_workers.submit_action(
                spec,
                "",
                page_title=page_title,
                page_url=page_url,
            )
            return

        def _on_selection(sel_text: str) -> None:
            if seq != self._ai_dispatch_seq:
                return
            if sel_text and sel_text.strip():
                self.ai_popover.show_loading(action_id, "selection")
                self._submit_ai_if_current(
                    seq,
                    spec,
                    sel_text,
                    page_title=page_title,
                    page_url=page_url,
                )
                return
            vp.extract_page_text(
                lambda page_txt: self._submit_ai_if_current(
                    seq,
                    spec,
                    page_txt,
                    page_title=page_title,
                    page_url=page_url,
                )
            )

        vp.extract_selection_text(_on_selection)

    def _submit_ai_if_current(
        self,
        seq: int,
        spec,  # noqa: ANN001
        text: str,
        *,
        page_title: str,
        page_url: str,
        image_bytes: bytes | None = None,
    ) -> None:
        if seq != self._ai_dispatch_seq or self.ollama_workers is None:
            return
        self.ollama_workers.submit_action(
            spec,
            text,
            page_title=page_title,
            page_url=page_url,
            image_bytes=image_bytes,
        )

    def _on_ai_popover_action_requested(self, action_id: str) -> None:
        self.on_ai_action_requested(action_id, None)

    def _on_ai_rerun_requested(self) -> None:
        self.on_ai_action_requested(self._last_ai_action_id, self._last_ai_selected_text)

    def _on_ollama_health_updated(self, status: object) -> None:
        if isinstance(status, OllamaHealthStatus):
            self._ollama_online = status.online
            self.ai_popover.set_online_status(status.online, models=status.models)
            self._update_top_pill_context()

    def _on_ollama_action_completed(self, _req_id: int, result: object) -> None:
        if not isinstance(result, ActionExecutionResult):
            return
        self._ollama_online = True
        self.ai_popover.set_online_status(True)
        self.ai_popover.show_result(result.action_id, result.display_text)
        self._update_top_pill_context()
        self._reposition_overlays()

    def _on_ollama_action_failed(self, _req_id: int, action_id: str, error_msg: str) -> None:
        if "unavailable" in error_msg.lower() or "connect" in error_msg.lower():
            self._ollama_online = False
            self.ai_popover.set_online_status(False)
            self._update_top_pill_context()
        self.ai_popover.show_error(action_id, f"Ollama offline or error:\n{error_msg}")
        self._reposition_overlays()

    # ------------------------------------------------------------------
    # Pass 3: Sanitized Evidence Capture, Handoff, IPC & Command Palette
    # ------------------------------------------------------------------

    def capture_sanitized_evidence(
        self,
        *,
        redacted: bool = True,
        auto_handoff: bool = False,
    ) -> None:
        """Run CSS blur redaction -> 1-frame capture -> guaranteed cleanup -> 85% JPEG."""
        vp = self.active_viewport()
        if vp is None:
            self._show_toast("📸 Open a tab before capturing evidence")
            return
        ws = self.active_workspace()
        tab = self.service.get_active_tab(ws.id)
        url = vp.current_url() or (tab.url if tab else "about:blank")
        title = vp.title() or (tab.title if tab else url)

        def _on_complete(artifact: CaptureArtifact) -> None:
            self._latest_capture = artifact
            if auto_handoff:
                res = self.handoff_service.handoff_capture(artifact, copy_image=True)
                self._show_toast(
                    f"📋 T-Notes Handoff ready: {res.jpg_path.name}",
                    "#10B981",
                )
            self.capture_popover.set_artifact(artifact)
            self._reposition_overlays()

        def _on_error(msg: str) -> None:
            self._show_toast(f"📸 Capture failed: {msg}", "#FF4D2E")

        self.capture_service.capture_viewport_async(
            vp,
            url=url,
            title=title,
            workspace_name=ws.name,
            redacted=redacted,
            on_complete=_on_complete,
            on_error=_on_error,
        )

    def _on_capture_copy_jpeg(self) -> None:
        if self._latest_capture is None:
            return
        copied = self.handoff_service.copy_jpeg_to_clipboard(self._latest_capture.jpeg_bytes)
        self._show_toast(
            "📋 Copied 85% JPEG to Clipboard" if copied else "📋 Clipboard unavailable",
            "#10B981" if copied else "#FF4D2E",
        )

    def _on_capture_copy_markdown(self) -> None:
        if self._latest_capture is None:
            return
        res = self.handoff_service.handoff_capture(self._latest_capture, copy_image=False)
        md = format_markdown_citation(self._latest_capture, image_path=res.jpg_path)
        self.handoff_service.copy_text_to_clipboard(md)
        self._show_toast(f"📝 Copied Markdown + Handoff ({res.jpg_path.name})", "#10B981")

    def _on_capture_save(self) -> None:
        if self._latest_capture is None:
            return
        saved = self.capture_service.save_capture(self._latest_capture)
        self._show_toast(f"💾 Saved {saved.name}", "#10B981")

    def open_external_request(self, request: OpenUrlRequest) -> None:
        """Handle inbound CLI or `bowser://` URI navigation on the active window."""
        target_ws: Workspace | None = None
        if request.ephemeral:
            target_ws = self.service.create_ephemeral_workspace(
                request.workspace or None,
                request.url,
            )
            self._active_workspace_id = target_ws.id
            self.set_overview_visible(False)
            self._sync_active_workspace_ui(show_toast=True)
        else:
            if request.workspace:
                wanted = request.workspace.strip().lower()
                for ws in self.service.list_workspaces():
                    if ws.name.lower() == wanted:
                        target_ws = ws
                        break
            if target_ws is None:
                target_ws = self.active_workspace()
            self.service.open_tab(target_ws.id, request.url, request.url)
            self.switch_workspace(target_ws.id, show_toast=False)

        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_command_palette(self) -> None:
        if self.command_palette.isVisible():
            self.command_palette.hide()
            return
        items = self._build_palette_items()
        self.command_palette.open_with_items(items)
        self._reposition_overlays()

    def _build_palette_items(self) -> list[PaletteItem]:
        items: list[PaletteItem] = []

        # 1. @ Workspaces & Open Tabs
        for ws in self.service.list_workspaces():
            badge = "Hibernated" if ws.is_hibernated else ws.kind.title()
            items.append(
                PaletteItem(
                    item_id=f"ws:{ws.id}",
                    category="workspace_tab",
                    prefix="@",
                    emoji="🧭",
                    title=f"Switch to {ws.name}",
                    subtitle=f"Workspace · {badge}",
                    payload=(("kind", "workspace"), ("workspace_id", ws.id)),
                )
            )
            for tab in self.service.list_tabs(ws.id):
                items.append(
                    PaletteItem(
                        item_id=f"tab:{tab.id}",
                        category="workspace_tab",
                        prefix="@",
                        emoji="🗂️",
                        title=tab.title or tab.url,
                        subtitle=f"{ws.name} · {tab.url}",
                        payload=(
                            ("kind", "tab"),
                            ("workspace_id", ws.id),
                            ("tab_id", tab.id),
                        ),
                    )
                )

        # 2. ★/* Global Favorites, Workspace Favorites & Side-Apps
        for fav in self.service.list_global_favorites():
            items.append(
                PaletteItem(
                    item_id=f"gfav:{fav.id}",
                    category="favorite_side_app",
                    prefix="★",
                    emoji=fav.icon_emoji,
                    title=fav.title,
                    subtitle=f"Global Favorite · {fav.url}",
                    payload=(("kind", "favorite"), ("workspace_id", None), ("url", fav.url)),
                )
            )
        for ws in self.service.list_workspaces():
            for fav in self.service.list_workspace_favorites(ws.id):
                items.append(
                    PaletteItem(
                        item_id=f"wfav:{fav.id}",
                        category="favorite_side_app",
                        prefix="★",
                        emoji=fav.icon_emoji,
                        title=fav.title,
                        subtitle=f"{ws.name} Favorite · {fav.url}",
                        payload=(("kind", "favorite"), ("workspace_id", ws.id), ("url", fav.url)),
                    )
                )
        for app in self.service.list_side_apps():
            items.append(
                PaletteItem(
                    item_id=f"side:{app.id}",
                    category="favorite_side_app",
                    prefix="★",
                    emoji=app.icon_emoji,
                    title=f"Side-App: {app.title}",
                    subtitle=f"{app.view_mode.title()} · {app.url}",
                    payload=(("kind", "side_app"), ("side_app_id", app.id)),
                )
            )

        # 3. > Bowser Commands
        commands = (
            ("cmd:shield", "🛡️", "Toggle Read-Only Shield", "Ctrl+Alt+R · Active domain", "toggle_read_only_shield"),
            ("cmd:capture", "📸", "Capture Sanitized Evidence", "Ctrl+Alt+S · CSS blur + 85% JPEG", "capture_sanitized_evidence"),
            ("cmd:ephemeral", "⚡", "New Ephemeral Mission", "Alt+N · Disposable profile", "new_ephemeral_workspace"),
            ("cmd:split", "◫", "Toggle Split View", "Alt+S", "toggle_split_view"),
            ("cmd:side", "📱", "Toggle Side-App Pane", "Alt+R", "toggle_side_pane"),
            ("cmd:hib_inactive", "🌙", "Hibernate Inactive Workspaces", "Dispose background tabs", "hibernate_inactive"),
            ("cmd:handoff", "📋", "Copy T-Notes Handoff", "Capture + clipboard + handoff sidecar", "copy_tnotes_handoff"),
            ("cmd:register_uri", "🔗", "Register bowser:// Protocol", "Opt-in HKCU Windows URI handler", "register_bowser_uri"),
            ("cmd:startup", "🚀", "Toggle Start at Windows Startup", "Launch minimized to tray on Windows login", "toggle_windows_startup"),
        )
        for item_id, emoji, title, subtitle, cmd_key in commands:
            items.append(
                PaletteItem(
                    item_id=item_id,
                    category="command",
                    prefix=">",
                    emoji=emoji,
                    title=title,
                    subtitle=subtitle,
                    payload=(("kind", "command"), ("command", cmd_key)),
                )
            )

        # 4. # Web Memory Entries
        for entry in self.web_memory_service.repo.list_recent(limit=30):
            items.append(
                PaletteItem(
                    item_id=f"mem:{entry.id}",
                    category="web_memory",
                    prefix="#",
                    emoji="🧠",
                    title=entry.title or entry.url,
                    subtitle=f"{entry.domain} · {entry.url}",
                    payload=(("kind", "memory"), ("url", entry.url), ("title", entry.title)),
                )
            )

        # 5. ? Local Ollama Micro-Skills
        for spec in list_action_specs():
            items.append(
                PaletteItem(
                    item_id=f"ai:{spec.action_id}",
                    category="ai_skill",
                    prefix="?",
                    emoji=spec.emoji,
                    title=spec.label,
                    subtitle="Run local Ollama micro-skill on active page/selection",
                    payload=(("kind", "ai_skill"), ("action_id", spec.action_id)),
                )
            )
        return items

    def _on_palette_item_executed(self, item: object) -> None:
        if not isinstance(item, PaletteItem):
            return
        data = item.payload_dict()
        kind = data.get("kind")

        if kind == "workspace":
            self.switch_workspace(int(data["workspace_id"]), show_toast=True)
            return
        if kind == "tab":
            ws_id = int(data["workspace_id"])
            tab_id = int(data["tab_id"])
            self.service.activate_tab(ws_id, tab_id)
            self.switch_workspace(ws_id, show_toast=False)
            return
        if kind == "favorite":
            target_ws = data.get("workspace_id")
            ws_id = int(target_ws) if target_ws is not None else self._active_workspace_id
            self.service.open_tab(ws_id, str(data["url"]), item.title)
            self.switch_workspace(ws_id, show_toast=False)
            return
        if kind == "side_app":
            self.open_side_app(int(data["side_app_id"]))
            return
        if kind == "memory":
            self._on_memory_result_selected(str(data["url"]), str(data["title"]))
            return
        if kind == "ai_skill":
            self.on_ai_action_requested(str(data["action_id"]), None)
            return
        if kind == "command":
            cmd = str(data.get("command") or "")
            if cmd == "hibernate_inactive":
                self._hibernate_inactive_workspaces()
            elif cmd == "copy_tnotes_handoff":
                self.capture_sanitized_evidence(redacted=True, auto_handoff=True)
            elif cmd == "register_bowser_uri":
                ok, msg = register_bowser_protocol()
                self._show_toast(msg if ok else msg, "#10B981" if ok else "#FF4D2E")
            elif cmd == "toggle_windows_startup":
                currently_enabled = is_windows_startup_enabled()
                self._on_startup_toggled(not currently_enabled)
            else:
                self.handle_action(cmd)

    # ------------------------------------------------------------------
    # Tray Icon, Global Alt+F8 Toggle & Windows Startup
    # ------------------------------------------------------------------

    def toggle_window_visibility(self) -> None:
        """Show & focus Bowser when hidden/minimized, or minimize/hide to tray when active."""
        if self.isVisible() and not self.isMinimized():
            if self.tray_icon is not None:
                self.hide()
            else:
                self.showMinimized()
            return

        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self._hotkey_registered:
            bring_window_to_front(int(self.winId()))

    def _on_tray_overview_requested(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.set_overview_visible(True)

    def _on_tray_palette_requested(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.toggle_command_palette()

    def _on_startup_toggled(self, enabled: bool) -> None:
        ok, msg = set_windows_startup(enabled, start_minimized=True)
        if self.tray_icon is not None:
            self.tray_icon.set_startup_checked(enabled if ok else is_windows_startup_enabled())
        self._show_toast(
            "🚀 Windows Startup ON" if (ok and enabled) else ("🚀 Windows Startup OFF" if ok else msg),
            "#10B981" if ok else "#FF4D2E",
        )

    def quit_application(self) -> None:
        """Fully shut down Bowser (bypassing minimize-to-tray)."""
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _hibernate_inactive_workspaces(self) -> None:
        hibernated_count = 0
        for ws in self.service.list_workspaces():
            if ws.id == self._active_workspace_id or ws.is_hibernated:
                continue
            self._dispose_workspace_viewports(ws.id)
            self.service.set_workspace_hibernated(ws.id, True)
            hibernated_count += 1
        self._show_toast(f"🌙 Hibernated {hibernated_count} inactive workspace(s)")
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()

    # ------------------------------------------------------------------
    # Edge Hover & Overlay Geometry
    # ------------------------------------------------------------------

    def handle_pointer_sample(self, x: float, y: float, mouse_pressed: bool) -> None:
        """Forward global pointer coordinates to Top-Center and Middle-Right hover controllers."""
        now_ms = self._clock_ms()
        win_w = float(self.width())
        win_h = float(self.height())

        inside_top = self.top_pill.isVisible() and self.top_pill.geometry().contains(int(x), int(y))
        inside_right = self.right_popover.isVisible() and self.right_popover.geometry().contains(
            int(x), int(y)
        )

        self.top_hover.on_pointer(
            x,
            y,
            win_w,
            win_h,
            now_ms,
            inside_overlay=inside_top,
            mouse_pressed=mouse_pressed,
        )
        self.right_hover.on_pointer(
            x,
            y,
            win_w,
            win_h,
            now_ms,
            inside_overlay=inside_right,
            mouse_pressed=mouse_pressed,
        )
        self._sync_hover_overlays()
        self._ensure_hover_timer()

    def _on_hover_tick(self) -> None:
        now_ms = self._clock_ms()
        self.top_hover.tick(now_ms)
        self.right_hover.tick(now_ms)
        self._sync_hover_overlays()
        if not (self.top_hover.needs_tick() or self.right_hover.needs_tick()):
            self._hover_timer.stop()

    def _ensure_hover_timer(self) -> None:
        if self.top_hover.needs_tick() or self.right_hover.needs_tick():
            if not self._hover_timer.isActive():
                self._hover_timer.start()
        elif self._hover_timer.isActive():
            self._hover_timer.stop()

    def _sync_hover_overlays(self) -> None:
        show_top = self.top_hover.is_overlay_visible
        show_right = self.right_hover.is_overlay_visible

        if show_top != self.top_pill.isVisible():
            self.top_pill.setVisible(show_top)
            if show_top:
                self.top_pill.raise_()
        if show_right != self.right_popover.isVisible():
            self.right_popover.setVisible(show_right)
            if show_right:
                self.right_popover.raise_()

        self.top_nub.setVisible(not show_top)
        self.right_nub.setVisible(not show_right)
        self._reposition_overlays()

    def _reposition_overlays(self) -> None:
        w = self.width()
        h = self.height()

        # Edge nubs
        self.top_nub.move((w - self.top_nub.width()) // 2, 4)
        self.top_nub.raise_()
        self.right_nub.move(w - self.right_nub.width() - 4, (h - self.right_nub.height()) // 2)
        self.right_nub.raise_()

        # Top Glass Pill (centered, clamped inside window)
        self.top_pill.adjustSize()
        pill_x = max(10, (w - self.top_pill.width()) // 2)
        self.top_pill.move(pill_x, 10)
        if self.top_pill.isVisible():
            self.top_pill.raise_()

        # Right Side-App Popover (middle-right)
        self.right_popover.adjustSize()
        pop_x = max(10, w - self.right_popover.width() - 12)
        pop_y = max(16, (h - self.right_popover.height()) // 2)
        self.right_popover.move(pop_x, pop_y)
        if self.right_popover.isVisible():
            self.right_popover.raise_()

        # Centered Spotlight URL bar
        self.spotlight.adjustSize()
        spot_x = max(16, (w - self.spotlight.width()) // 2)
        spot_y = max(48, int(h * 0.22))
        self.spotlight.move(spot_x, spot_y)
        if self.spotlight.isVisible():
            self.spotlight.raise_()

        # Floating SidePane (direct child overlay when undocked)
        if self.side_pane.is_floating and self.side_pane.parent() is self:
            pane_w = min(400, max(340, int(w * 0.32)))
            pane_h = max(240, h - 72)
            pane_rect = QRect(w - pane_w - 14, 54, pane_w, pane_h)
            self.side_pane.setGeometry(pane_rect)
            if self.side_pane.isVisible():
                self.side_pane.raise_()

        # Web Memory Drawer (centered overlay)
        drawer_x = max(16, (w - self.web_memory_drawer.width()) // 2)
        drawer_y = max(52, int((h - self.web_memory_drawer.height()) * 0.35))
        self.web_memory_drawer.move(drawer_x, drawer_y)
        if self.web_memory_drawer.isVisible():
            self.web_memory_drawer.raise_()

        # AI Preview Popover (right-aligned floating overlay)
        ai_x = max(16, w - self.ai_popover.width() - 20)
        ai_y = max(56, min(int(h * 0.14), max(56, h - self.ai_popover.height() - 24)))
        self.ai_popover.move(ai_x, ai_y)
        if self.ai_popover.isVisible():
            self.ai_popover.raise_()

        # Capture Preview Popover (right-aligned floating overlay)
        cap_x = max(16, w - self.capture_popover.width() - 20)
        cap_y = max(56, min(int(h * 0.16), max(56, h - self.capture_popover.height() - 24)))
        self.capture_popover.move(cap_x, cap_y)
        if self.capture_popover.isVisible():
            self.capture_popover.raise_()

        # Unified Command Palette (centered modal)
        pal_x = max(16, (w - self.command_palette.width()) // 2)
        pal_y = max(48, int((h - self.command_palette.height()) * 0.30))
        self.command_palette.move(pal_x, pal_y)
        if self.command_palette.isVisible():
            self.command_palette.raise_()

        # Bottom-right Workspace Toast
        self.toast.adjustSize()
        toast_x = max(12, w - self.toast.width() - 18)
        toast_y = max(12, h - self.toast.height() - 18)
        self.toast.move(toast_x, toast_y)
        if self.toast.isVisible():
            self.toast.raise_()

        # Bottom-right Shield Blocked Toast (stacked cleanly above WorkspaceToast if visible)
        self.shield_toast.adjustSize()
        shield_x = max(12, w - self.shield_toast.width() - 18)
        bottom_offset = self.toast.height() + 26 if self.toast.isVisible() else 18
        shield_y = max(12, h - self.shield_toast.height() - bottom_offset)
        self.shield_toast.move(shield_x, shield_y)
        if self.shield_toast.isVisible():
            self.shield_toast.raise_()

    # ------------------------------------------------------------------
    # Window Events & Clean Shutdown
    # ------------------------------------------------------------------

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        self._reposition_overlays()

    def nativeEvent(self, event_type, message):  # noqa: ANN001, ANN201
        if self._hotkey_registered and is_hotkey_native_event(event_type, message):
            self.toggle_window_visibility()
            return True, 0
        handled, result = process_native_event(self, event_type, message, rim_px=6, corner_px=12)
        if handled:
            return True, result
        return super().nativeEvent(event_type, message)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.tray_icon is not None and not self._force_quit:
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray_icon.showMessage(
                    "Bowser 🔥",
                    "Running in the tray — press Alt+F8 or click 🔥 to reopen.",
                    self.tray_icon.icon(),
                    2500,
                )
            return

        if self._hotkey_registered:
            unregister_global_hotkey(int(self.winId()))
            self._hotkey_registered = False
        if self.tray_icon is not None:
            self.tray_icon.hide()

        self._hover_timer.stop()
        self._memory_embed_timer.stop()
        for timer in list(self._capture_timers.values()):
            timer.stop()
            timer.deleteLater()
        self._capture_timers.clear()

        if self.embedding_worker is not None:
            self.embedding_worker.stop(5000)
        if self.ollama_workers is not None:
            self.ollama_workers.shutdown(5000)
        if self.ipc_server is not None:
            self.ipc_server.close()

        for tab_id in list(self._tab_viewports.keys()):
            self._dispose_tab_viewport(tab_id)
        self.side_pane.dispose_viewport()
        if self.profile_manager is not None:
            self.profile_manager.shutdown()
        super().closeEvent(event)
