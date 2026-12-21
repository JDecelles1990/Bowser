"""Frameless Dark Neon Glass MainWindow coordinating Focus Canvas, Overlays, and Overview."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QCursor, QDesktopServices, QGuiApplication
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
from src.core.autoscroll import AutoScrollController, AutoScrollState
from src.core.command_palette import PaletteItem
from src.core.detach_bubble import (
    DetachedTabTransferPayload,
    can_detach_tab,
    can_enter_bubble_mode,
    cascade_bubble_origin,
    clamp_rect_to_available,
    should_tear_off_tab,
)
from src.core.hover import (
    EdgeHoverController,
    RectTuple,
    bridge_rect,
    middle_left_zone,
    middle_right_zone,
    point_in_overlay_union,
    top_center_zone,
)
from src.core.models import CaptureArtifact, Tab, Workspace
from src.core.ollama_actions import (
    PAGE_ACTION_ORDER,
    get_action_spec,
    list_action_specs,
    normalize_selection_text,
)
from src.core.shortcuts import ShortcutRegistry
from src.core.tts_bridge import TtsDispatchResult
from src.core.uri_router import OpenUrlRequest, build_google_search_url, is_safe_external_url
from src.core.viewport import (
    ViewportFactory,
    ViewportProtocol,
    extract_hostname,
    normalize_url_input,
)
from src.core.window_routing import DEFAULT_MAX_POPUPS, WindowOpenKind, route_window_open
from src.repositories.downloads_repo import DownloadsRepository
from src.repositories.permissions_repo import PermissionsRepository
from src.repositories.redaction_repo import RedactionRepository
from src.repositories.settings_repo import SettingsRepository
from src.repositories.shield_repo import ShieldRepository
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.browser_service import BrowserService
from src.services.capture_service import CaptureService, format_markdown_citation
from src.services.downloads_service import DownloadsService, sanitize_filename
from src.services.handoff_service import HandoffService
from src.services.ipc_bridge import BowserSingleInstance, register_bowser_protocol
from src.services.ollama_client import ActionExecutionResult, OllamaClient, OllamaHealthStatus
from src.services.ollama_worker import OllamaWorkerManager
from src.services.permissions_service import PermissionsService
from src.services.profile_manager import ProfileManager
from src.services.settings_service import SettingsService
from src.services.shield_service import ShieldService
from src.services.thumbnail_service import ThumbnailService
from src.services.tts_bridge_service import TtsBridgeService
from src.services.web_memory_service import EmbeddingWorker, WebMemoryService
from src.services.windows_integration import is_windows_startup_enabled, set_windows_startup
from src.ui.ai_popover import AIPopover
from src.ui.autoscroll_rail import BottomAutoScrollRail
from src.ui.bubble_window import BUBBLE_SIZE, DragGhostBubble, FloatingFaviconBubble
from src.ui.capture_popover import CapturePopover
from src.ui.command_palette import CommandPalette
from src.ui.devtools_window import DevToolsWindow
from src.ui.downloads_drawer import DownloadsDrawer
from src.ui.popup_dialog import PopupDialog
from src.ui.frameless_win32 import (
    bring_window_to_front,
    enable_win32_snap_styles,
    is_hotkey_native_event,
    process_native_event,
    process_nccalcsize_event,
    register_global_hotkey,
    unregister_global_hotkey,
)
from src.ui.left_tab_rail import LeftTabRail, TabPreviewCard
from src.ui.overlays import (
    EdgeGlowNub,
    FindInPageBar,
    RightSideAppPopover,
    SelectionQuickPill,
    ShieldBlockedToast,
    SpotlightUrlBar,
    TopGlassPill,
    TopWindowDragBar,
    WorkspaceToast,
)
from src.ui.overview_page import OverviewPage
from src.ui.permission_banner import PermissionPromptBanner
from src.ui.settings_page import SettingsPage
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
        tab_preview_delay_ms: int = 100,
        thumbnail_service: ThumbnailService | None = None,
        settings_service: SettingsService | None = None,
        permissions_service: PermissionsService | None = None,
        downloads_service: DownloadsService | None = None,
        tts_bridge_service: TtsBridgeService | None = None,
        enable_tray_icon: bool = False,
        enable_global_hotkey: bool = False,
        startup_enabled: bool = False,
        external_url_launcher: Callable[[str], bool] | None = None,
        clock_ms: Callable[[], float] = _monotonic_ms,
        start_in_overview: bool = False,
        window_id: str = "main",
        window_manager: object | None = None,
        initial_workspace_id: int | None = None,
        initial_transferred: tuple[Tab, ViewportProtocol | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.window_id = window_id
        self.window_manager: object | None = window_manager
        self._external_drag_target: bool = False
        self._closing_as_empty_source: bool = False
        self._bubble_window: FloatingFaviconBubble | None = None
        self._drag_ghost: DragGhostBubble | None = None
        self._tab_drag_in_progress: bool = False
        self._rail_refresh_deferred: bool = False
        self._pre_bubble_geometry: QRect | None = None
        self._pre_bubble_maximized: bool = False
        self._pre_bubble_fullscreen: bool = False
        self._has_active_hover_state: bool = False
        self.service = service
        self.shortcut_registry = shortcut_registry
        self.viewport_factory = viewport_factory
        self.profile_manager = profile_manager
        self.data_dir = (data_dir or service.repo.db.db_path.parent).resolve()
        self.settings_service = settings_service or SettingsService(
            SettingsRepository(service.repo.db)
        )
        self.shield_service = shield_service or ShieldService(
            ShieldRepository(service.repo.db),
            settings_service=self.settings_service,
        )
        self.permissions_service = permissions_service or PermissionsService(
            PermissionsRepository(service.repo.db),
            self.settings_service,
        )
        self.downloads_service = downloads_service or DownloadsService(
            DownloadsRepository(service.repo.db),
            self.settings_service,
            parent=self,
        )
        self.tts_bridge_service = tts_bridge_service or TtsBridgeService(self.settings_service)
        if self.profile_manager is not None:
            self.profile_manager.set_download_handler(self._on_profile_download_requested)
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
        self.thumbnail_service = thumbnail_service or ThumbnailService(
            service.repo,
            self.data_dir,
            is_private=lambda url, eph: self.web_memory_service.is_excluded(
                url,
                is_ephemeral=eph,
            )[0],
        )
        try:
            self.thumbnail_service.purge_orphans()
        except Exception:
            pass
        self.ipc_server = ipc_server
        self._capture_debounce_ms = max(0, int(capture_debounce_ms))
        self._preview_delay_ms = max(0, int(tab_preview_delay_ms))
        self._pending_preview_tab_id: int | None = None
        self._hovered_tile_tab_id: int | None = None
        self._clock_ms = clock_ms
        self._split_view_enabled: bool = False
        self._ollama_online: bool = False
        self._capture_timers: dict[int, QTimer] = {}
        self._ai_dispatch_seq: int = 0
        self._last_ai_action_id: str = "summarize_page"
        self._last_ai_selected_text: str | None = None
        self._inflight_ai_context: dict[int, tuple[str, str]] = {}
        self._pending_memory_query: str = ""
        self._latest_capture: CaptureArtifact | None = None
        self._force_quit: bool = False
        self._hotkey_registered: bool = False
        self._tray_hint_shown: bool = False
        self.tray_icon: BowserTrayIcon | None = None
        self._popup_dialogs: list[PopupDialog] = []
        self._devtools_window: DevToolsWindow | None = None
        self._adblock_counts: dict[str, int] = {}
        self._external_url_launcher: Callable[[str], bool] = external_url_launcher or (
            lambda u: bool(QDesktopServices.openUrl(QUrl(u)))
        )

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
        self._active_workspace_id: int = (
            int(initial_workspace_id)
            if initial_workspace_id is not None
            else self._resolve_initial_workspace_id()
        )

        # Root container with dynamic 2px glowing ambient border.
        self._root_frame = QFrame(self)
        self._root_frame.setObjectName("BowserRootFrame")
        self.setCentralWidget(self._root_frame)

        self._root_layout = QVBoxLayout(self._root_frame)
        self._root_layout.setContentsMargins(2, 16, 2, 2)
        self._root_layout.setSpacing(0)

        self.stack = QStackedWidget(self._root_frame)
        self._root_layout.addWidget(self.stack)

        # Index 0: Focus Canvas (QSplitter: Main Viewport Host + Docked SidePane)
        self.focus_canvas = QWidget(self.stack)
        self.focus_canvas.setObjectName("FocusCanvas")
        self._focus_layout = QHBoxLayout(self.focus_canvas)
        self._focus_layout.setContentsMargins(0, 0, 0, 0)
        self._focus_layout.setSpacing(0)

        self.focus_splitter = QSplitter(Qt.Orientation.Horizontal, self.focus_canvas)
        self._focus_layout.addWidget(self.focus_splitter)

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
            thumbnail_provider=self.thumbnail_service.get_thumbnail_bytes,
            audio_state_provider=self._get_tab_audio_state,
        )

        # Index 2: Native Settings Page
        self.settings_page = SettingsPage(
            settings_service=self.settings_service,
            permissions_service=self.permissions_service,
            shield_service=self.shield_service,
            web_memory_service=self.web_memory_service,
            capture_service=self.capture_service,
            shortcut_registry=self.shortcut_registry,
            data_dir=self.data_dir,
            browser_service=self.service,
            ollama_client=self.ollama_client,
            tts_bridge_service=self.tts_bridge_service,
            active_workspace_provider=lambda: self._active_workspace_id,
            parent=self.stack,
        )

        self.stack.addWidget(self.focus_canvas)
        self.stack.addWidget(self.overview_page)
        self.stack.addWidget(self.settings_page)

        # Direct-child Overlays raised above QStackedWidget (never reflowing webpages).
        self.top_drag_bar = TopWindowDragBar(self)
        self.top_nub = EdgeGlowNub("top", self)
        self.right_nub = EdgeGlowNub("right", self)
        self.left_nub = EdgeGlowNub("left", self)
        self.bottom_nub = EdgeGlowNub("bottom", self)
        self.top_pill = TopGlassPill(self)
        self.top_pill.hide()
        self.right_popover = RightSideAppPopover(self)
        self.right_popover.hide()
        self.left_tab_rail = LeftTabRail(self, window_id=self.window_id)
        self.left_tab_rail.hide()
        self.tab_preview_card = TabPreviewCard(self, mode="rail")
        self.tab_preview_card.hide()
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
        self.selection_quick_pill = SelectionQuickPill(self)
        self.selection_quick_pill.hide()
        self.capture_popover = CapturePopover(self)
        self.capture_popover.hide()
        self.command_palette = CommandPalette(self)
        self.command_palette.hide()
        self.permission_banner = PermissionPromptBanner(self)
        self.permission_banner.hide()
        self.find_bar = FindInPageBar(self)
        self.find_bar.hide()
        self.downloads_drawer = DownloadsDrawer(self)
        self.downloads_drawer.hide()
        self.autoscroll_rail = BottomAutoScrollRail(self)
        self.autoscroll_rail.hide()

        self.autoscroll_ctrl = AutoScrollController()
        self.autoscroll_ctrl.set_enabled(self.settings_service.get_autoscroll_enabled())
        self.autoscroll_ctrl.set_max_speed(self.settings_service.get_autoscroll_max_speed())
        self._autoscroll_last_tick_ms: float | None = None
        self._autoscroll_timer = QTimer(self)
        self._autoscroll_timer.setInterval(16)
        self._autoscroll_timer.timeout.connect(self._on_autoscroll_tick)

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
        self.left_hover = EdgeHoverController(middle_left_zone())
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(25)
        self._hover_timer.timeout.connect(self._on_hover_tick)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(self._preview_delay_ms)
        self._preview_timer.timeout.connect(self._on_preview_timer_fired)

        self._wire_signals()
        self._apply_initial_geometry()
        self.set_window_opacity_percent(
            self.settings_service.get_window_opacity_percent(),
            persist=False,
        )
        self._refresh_side_apps_popover()
        if initial_transferred is not None:
            tr_tab, tr_vp = initial_transferred
            self._mount_transferred_viewport(tr_tab, tr_vp)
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

        for tracked in (
            self,
            self._root_frame,
            self.stack,
            self.focus_canvas,
            self._viewport_host,
            self._viewport_stack,
            self.right_popover,
            self.top_pill,
            self.overview_page,
            self.settings_page,
        ):
            tracked.setMouseTracking(True)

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
        # Top Drag Bar & Top Glass Pill
        self.top_drag_bar.double_clicked.connect(self._toggle_maximize)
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
        self.top_pill.adblock_requested.connect(self.toggle_adblock_for_active_site)
        self.top_pill.web_memory_requested.connect(
            lambda: self.handle_action("toggle_web_memory")
        )
        self.top_pill.ai_popover_requested.connect(
            lambda: self.handle_action("toggle_ai_popover")
        )
        self.top_pill.capture_requested.connect(
            lambda: self.handle_action("capture_sanitized_evidence")
        )
        self.top_pill.downloads_requested.connect(lambda: self.handle_action("toggle_downloads"))
        self.top_pill.passthrough_requested.connect(lambda: self.handle_action("toggle_passthrough"))
        self.top_pill.settings_requested.connect(lambda: self.handle_action("open_settings"))
        self.top_pill.bubble_requested.connect(lambda: self.handle_action("toggle_bubble_mode"))
        self.top_pill.opacity_changed.connect(
            lambda pct: self.set_window_opacity_percent(pct, persist=False)
        )
        self.top_pill.opacity_committed.connect(
            lambda pct: self.set_window_opacity_percent(pct, persist=True)
        )
        self.top_pill.opacity_drag_started.connect(self.top_hover.lock_focus)
        self.top_pill.opacity_drag_finished.connect(self._on_top_pill_opacity_drag_finished)
        self.top_pill.minimize_requested.connect(self.showMinimized)
        self.top_pill.maximize_requested.connect(self._toggle_maximize)
        self.top_pill.close_requested.connect(self.close)

        # Right Sidebar Rail (Side-App icons)
        self.right_popover.side_app_selected.connect(self._on_right_rail_side_app_clicked)
        self.right_popover.unpin_side_app_requested.connect(self.unpin_side_app)
        self.right_popover.copy_side_app_url_requested.connect(self._on_right_rail_copy_url)
        self.right_popover.context_menu_opened.connect(self.right_hover.lock_focus)
        self.right_popover.context_menu_closed.connect(self._on_right_rail_context_menu_closed)
        self.right_popover.pin_current_tab_requested.connect(self.pin_current_tab_as_side_app)

        # Left Tab Rail & Preview Card
        self.left_tab_rail.tab_activated.connect(self._on_left_rail_tab_activated)
        self.left_tab_rail.tab_close_requested.connect(self._on_left_rail_tab_close_requested)
        self.left_tab_rail.tab_hovered.connect(self._on_left_rail_tab_hovered)
        self.left_tab_rail.tab_unhovered.connect(self._on_left_rail_tab_unhovered)
        self.left_tab_rail.tab_detach_requested.connect(self.detach_tab)
        self.left_tab_rail.tab_mute_requested.connect(self.toggle_mute_tab)
        self.left_tab_rail.tab_copy_url_requested.connect(self._on_preview_copy_url)
        self.left_tab_rail.tab_drag_started.connect(self._on_left_rail_drag_started)
        self.left_tab_rail.tab_drag_moved.connect(self._on_left_rail_drag_moved)
        self.left_tab_rail.tab_drag_finished.connect(self._on_left_rail_drag_finished)
        self.left_tab_rail.tab_drop_requested.connect(self._on_left_rail_tab_dropped)
        self.left_tab_rail.incompatible_drop_rejected.connect(
            lambda msg: self._show_toast(msg, "#F59E0B")
        )
        self.left_tab_rail.bubble_mode_requested.connect(self.toggle_bubble_mode)
        self.left_tab_rail.context_menu_opened.connect(self.left_hover.lock_focus)
        self.left_tab_rail.context_menu_closed.connect(self._on_left_rail_context_menu_closed)
        self.left_tab_rail.new_tab_requested.connect(lambda: self.handle_action("new_tab"))
        self.left_tab_rail.overview_requested.connect(lambda: self.handle_action("toggle_overview"))
        self.tab_preview_card.copy_url_requested.connect(self._on_preview_copy_url)
        self.tab_preview_card.close_tab_requested.connect(self._on_left_rail_tab_close_requested)
        self.tab_preview_card.mute_tab_requested.connect(self.toggle_mute_tab)
        self.tab_preview_card.detach_tab_requested.connect(self.detach_tab)

        # Side Pane
        self.side_pane.mode_toggled.connect(self.toggle_side_app_mode)
        self.side_pane.dock_toggled.connect(self._on_side_pane_dock_toggled)
        self.side_pane.open_in_tab_requested.connect(self._open_url_from_side_pane)
        self.side_pane.icon_changed.connect(self._on_side_pane_icon_changed)
        self.side_pane.permission_requested.connect(self._on_side_pane_permission_requested)
        self.side_pane.ai_context_action_requested.connect(self.on_ai_context_action)
        self.side_pane.search_google_requested.connect(self.open_google_search_in_side_panel)
        self.side_pane.read_aloud_requested.connect(self.speak_text_aloud)
        self.side_pane.selection_quick_pill_requested.connect(
            self.on_selection_quick_pill_requested
        )
        self.side_pane.selection_dismissed.connect(self.dismiss_selection_quick_pill)
        self.side_pane.closed.connect(self._on_side_pane_closed)

        # Settings Page, Permission Banner & Find Bar
        self.settings_page.back_requested.connect(lambda: self.set_settings_visible(False))
        self.settings_page.open_url_requested.connect(self._open_url_from_settings)
        self.settings_page.runtime_settings_changed.connect(self._apply_runtime_viewport_settings)
        self.settings_page.test_ollama_requested.connect(self._on_test_ollama_requested)
        self.settings_page.export_completed.connect(lambda msg: self._show_toast(msg, "#10B981"))
        self.settings_page.links_imported.connect(self._on_links_imported)
        self.settings_page.tts_feedback.connect(
            lambda msg, ok: self._show_toast(msg, "#10B981" if ok else "#F59E0B")
        )
        self.permission_banner.decision_made.connect(self._on_permission_decision_made)
        self.find_bar.find_requested.connect(self._on_find_requested)
        self.find_bar.closed.connect(self._on_find_closed)

        # Downloads Drawer & Service
        self.downloads_drawer.pause_requested.connect(self.downloads_service.pause)
        self.downloads_drawer.resume_requested.connect(self.downloads_service.resume)
        self.downloads_drawer.cancel_requested.connect(self.downloads_service.cancel)
        self.downloads_drawer.open_requested.connect(self.downloads_service.open_file)
        self.downloads_drawer.reveal_requested.connect(self.downloads_service.reveal_in_explorer)
        self.downloads_drawer.copy_url_requested.connect(self._on_download_copy_url)
        self.downloads_drawer.remove_requested.connect(self.downloads_service.remove)
        self.downloads_drawer.clear_completed_requested.connect(
            self.downloads_service.clear_completed
        )
        self.downloads_service.downloads_changed.connect(self._refresh_downloads_ui)
        self.downloads_service.download_started.connect(self._on_download_started)
        self.downloads_service.download_finished.connect(self._on_download_finished)

        # Spotlight
        self.spotlight.url_submitted.connect(self._on_spotlight_submitted)
        self.spotlight.favorite_clicked.connect(self._on_spotlight_favorite_clicked)
        self.spotlight.favorite_open_new_tab.connect(self._on_spotlight_favorite_open_new_tab)
        self.spotlight.favorite_copy_url_requested.connect(self._on_spotlight_favorite_copy_url)
        self.spotlight.favorite_toggle_scope_requested.connect(
            self._on_spotlight_favorite_toggle_scope
        )
        self.spotlight.favorite_unpin_requested.connect(self._on_spotlight_favorite_unpin)
        self.spotlight.pin_current_requested.connect(self._on_spotlight_pin_current)

        # Overview Page
        self.overview_page.focus_requested.connect(lambda: self.set_overview_visible(False))
        self.overview_page.tab_selected.connect(self._on_overview_tab_selected)
        self.overview_page.workspace_selected.connect(self._on_overview_workspace_selected)
        self.overview_page.favorite_open_requested.connect(self._on_overview_favorite_open)
        self.overview_page.new_tab_requested.connect(self._on_overview_new_tab)
        self.overview_page.close_tab_requested.connect(self._on_overview_close_tab)
        self.overview_page.mute_tab_requested.connect(self.toggle_mute_tab)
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

        # AI Popover & Selection Quick-Pill
        self.ai_popover.action_requested.connect(self._on_ai_popover_action_requested)
        self.ai_popover.rerun_requested.connect(self._on_ai_rerun_requested)
        self.ai_popover.search_selection_requested.connect(self.open_google_search_in_side_panel)
        self.ai_popover.read_aloud_requested.connect(self.speak_text_aloud)
        self.ai_popover.dismissed.connect(self._on_ai_popover_dismissed)
        self.selection_quick_pill.explain_requested.connect(
            lambda txt, anc: self.on_ai_context_action("explain_selection", txt, anc)
        )
        self.selection_quick_pill.translate_requested.connect(
            lambda txt, anc: self.on_ai_context_action("translate_en_fr", txt, anc)
        )
        self.selection_quick_pill.explain_and_translate_requested.connect(
            lambda txt, anc: self.on_ai_context_action("explain_and_translate", txt, anc)
        )
        self.selection_quick_pill.search_google_requested.connect(
            self.open_google_search_in_side_panel
        )
        self.selection_quick_pill.read_aloud_requested.connect(self.speak_text_aloud)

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

    @property
    def is_bubbled(self) -> bool:
        return self._bubble_window is not None and self._bubble_window.isVisible()

    @property
    def bubble_window(self) -> FloatingFaviconBubble | None:
        return self._bubble_window

    def window_tabs(self) -> list[Tab]:
        """Return ordered tabs in the active workspace owned by THIS MainWindow."""
        if self.window_manager is not None:
            return self.window_manager.owned_tabs_for_window(  # type: ignore[union-attr]
                self.window_id,
                self._active_workspace_id,
            )
        return self.service.list_tabs(self._active_workspace_id)

    def active_window_tab(self) -> Tab | None:
        tabs = self.window_tabs()
        for tab in tabs:
            if tab.is_active:
                return tab
        return tabs[0] if tabs else None

    def _register_new_tab_owner(self, tab: Tab) -> Tab:
        if self.window_manager is not None:
            self.window_manager.claim_tab(self.window_id, tab.id)  # type: ignore[union-attr]
        self._auto_restore_if_bubbled_with_multiple_tabs()
        return tab

    def _auto_restore_if_bubbled_with_multiple_tabs(self) -> None:
        if self.is_bubbled and len(self.window_tabs()) >= 2:
            self.restore_from_bubble()

    def active_viewport(self) -> ViewportProtocol | None:
        tab = self.active_window_tab()
        if tab is None:
            return None
        return self._tab_viewports.get(tab.id)

    def _bind_viewport_callbacks(self, ws: Workspace, tab_id: int, vp: ViewportProtocol) -> None:
        vp.set_callbacks(
            on_url_changed=lambda new_url, tid=tab_id: self._on_viewport_url_changed(
                tid, new_url
            ),
            on_title_changed=lambda new_title, tid=tab_id: self._on_viewport_title_changed(
                tid, new_title
            ),
            on_load_finished=lambda ok, tid=tab_id: self._on_viewport_load_finished(tid, ok),
            on_ai_action_requested=self.on_ai_action_requested,
            on_ai_context_action=self.on_ai_context_action,
            on_search_google_side_panel=self.open_google_search_in_side_panel,
            on_read_aloud=self.speak_text_aloud,
            on_selection_quick_pill_requested=self.on_selection_quick_pill_requested,
            on_selection_dismissed=self.dismiss_selection_quick_pill,
            on_create_window=lambda kind, tid=tab_id: self._on_viewport_create_window(tid, kind),
            on_audible_changed=lambda audible, tid=tab_id: self._on_viewport_audible_changed(
                tid, audible
            ),
            on_icon_changed=lambda data, tid=tab_id: self._on_viewport_icon_changed(tid, data),
            on_permission_requested=lambda origin, ptype, respond, eph=(ws.kind == "ephemeral"): (
                self._handle_permission_request(origin, ptype, eph, respond)
            ),
        )

    def _mount_transferred_viewport(
        self,
        tab: Tab,
        viewport: ViewportProtocol | None,
        *,
        preserve_muted: bool | None = None,
    ) -> None:
        ws = self.active_workspace()
        self._active_workspace_id = tab.workspace_id
        if viewport is None:
            return
        self._bind_viewport_callbacks(ws, tab.id, viewport)
        if preserve_muted is not None:
            viewport.set_muted(preserve_muted)
        self._tab_viewports[tab.id] = viewport
        self._viewport_stack.addWidget(viewport.widget())

    def extract_tab_for_transfer(self, tab_id: int) -> tuple[Tab | None, ViewportProtocol | None]:
        """Detach `tab_id` and its live viewport from this window WITHOUT disposing the viewport."""
        tab = self.service.repo.get_tab(tab_id)
        timer = self._capture_timers.pop(tab_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        if self.tab_preview_card.current_tab_id == tab_id:
            self.hide_tab_preview_immediately()

        vp = self._tab_viewports.pop(tab_id, None)
        if vp is not None:
            if self._devtools_window is not None and self._devtools_window.isVisible():
                self._devtools_window.detach()
            vp.set_callbacks()
            self._viewport_stack.removeWidget(vp.widget())
        return tab, vp

    def accept_transferred_tab(
        self,
        tab: Tab,
        viewport: ViewportProtocol | None,
        *,
        preserve_muted: bool | None = None,
    ) -> None:
        """Mount a transferred tab & its live viewport into this window and focus it."""
        if self.is_bubbled:
            self.restore_from_bubble()
        self._mount_transferred_viewport(tab, viewport, preserve_muted=preserve_muted)
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=False)
        if viewport is not None:
            QTimer.singleShot(0, viewport.widget().show)

    def _ensure_tab_viewport(self, ws: Workspace, tab_id: int, url: str) -> ViewportProtocol:
        vp = self._tab_viewports.get(tab_id)
        if vp is None:
            vp = self.viewport_factory(ws.profile_key, ws.kind == "ephemeral", "desktop")
            self._bind_viewport_callbacks(ws, tab_id, vp)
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
        self.refresh_left_tab_rail()

    def _on_viewport_title_changed(self, tab_id: int, new_title: str) -> None:
        self.service.update_tab_navigation(tab_id, title=new_title)
        self.refresh_left_tab_rail()

    def _on_viewport_icon_changed(self, tab_id: int, png_bytes: bytes) -> None:
        if self.thumbnail_service.store_favicon(tab_id, png_bytes):
            self.refresh_left_tab_rail()
            self._refresh_bubble_state()
        tab = self.service.repo.get_tab(tab_id)
        vp = self._tab_viewports.get(tab_id)
        url = (vp.current_url() if vp is not None else "") or (tab.url if tab is not None else "")
        if url and png_bytes:
            updated = self.service.refresh_favorite_favicons_for_url(
                url,
                png_bytes,
                data_dir=self.data_dir,
            )
            if updated > 0:
                if self.spotlight.isVisible():
                    self._refresh_spotlight_favorites()
                if self.stack.currentIndex() == 1:
                    self.overview_page.refresh()

    def _capture_tab_thumbnail(self, tab_id: int) -> None:
        if self.stack.currentIndex() != 0:
            return
        vp = self._tab_viewports.get(tab_id)
        if vp is None or self._viewport_stack.currentWidget() is not vp.widget():
            return
        vp.capture_thumbnail(lambda png, tid=tab_id: self._on_thumbnail_captured(tid, png))

    def _on_thumbnail_captured(self, tab_id: int, png_bytes: bytes) -> None:
        if not png_bytes:
            return
        if self.thumbnail_service.store_thumbnail(tab_id, png_bytes):
            if (
                self.tab_preview_card.isVisible()
                and self.tab_preview_card.current_tab_id == tab_id
            ):
                self.show_tab_preview(tab_id)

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
        self._capture_tab_thumbnail(tab_id)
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
        self.dismiss_selection_quick_pill()
        ws = self.active_workspace()
        self._apply_accent_stylesheet(ws.accent_hex)

        tab = self.active_window_tab()
        if tab is None:
            if self.window_manager is not None and self.window_id != self.window_manager.primary_window_id:  # type: ignore[union-attr]
                return
            tab = self.service.open_tab(ws.id, "about:blank", f"{ws.name} — New Tab")
            self._register_new_tab_owner(tab)

        vp = self._ensure_tab_viewport(ws, tab.id, tab.url)
        outgoing_widget = self._viewport_stack.currentWidget()
        if outgoing_widget is not None and outgoing_widget is not vp.widget():
            for existing_tid, existing_vp in self._tab_viewports.items():
                if existing_vp.widget() is outgoing_widget:
                    self._capture_tab_thumbnail(existing_tid)
                    break

        self._viewport_stack.setCurrentWidget(vp.widget())
        self._update_top_pill_context()
        self.refresh_left_tab_rail()
        if self._devtools_window is not None and self._devtools_window.isVisible():
            self._devtools_window.attach_to_viewport(vp, tab.title)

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
        tab = self.active_window_tab()
        vp = self.active_viewport()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        host = extract_hostname(url)
        shielded = self.shield_service.is_shielded(host) if host else False
        blocked_count = self.shield_toast.blocked_count_for(host) if host else 0
        adblock_enabled = self.shield_service.is_adblock_enabled()
        adblock_bypassed = self.shield_service.is_site_adblock_bypassed(host) if host else False
        adblock_count = self._adblock_counts.get(host, 0) if host else 0
        self.top_pill.set_context(
            workspace_name=ws.name,
            url=url,
            passthrough_enabled=self.shortcut_registry.passthrough_enabled,
            can_back=vp.can_go_back() if vp is not None else False,
            can_forward=vp.can_go_forward() if vp is not None else False,
            shielded=shielded,
            blocked_count=blocked_count,
            adblock_enabled=adblock_enabled,
            adblock_bypassed=adblock_bypassed,
            adblock_count=adblock_count,
            ollama_online=self._ollama_online,
            active_downloads=self.downloads_service.active_count(),
        )
        self.top_pill.set_bubble_available(can_enter_bubble_mode(len(self.window_tabs())))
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
            self._refresh_spotlight_favorites()
            self.spotlight.open_with_url(ws.name, current_url)
            self._reposition_overlays()
            return

        if action == "new_tab":
            ws = self.active_workspace()
            active_tab = self.active_window_tab()
            active_vp = self.active_viewport()
            live_url = (
                active_vp.current_url()
                if active_vp is not None
                else (active_tab.url if active_tab is not None else "about:blank")
            )
            live_title = (
                active_vp.title()
                if active_vp is not None
                else (active_tab.title if active_tab is not None else None)
            )
            duplicated = self.service.duplicate_active_tab(
                ws.id,
                live_url=live_url,
                live_title=live_title,
            )
            self._register_new_tab_owner(duplicated)
            self.set_overview_visible(False)
            self._sync_active_workspace_ui(show_toast=False)
            self._refresh_spotlight_favorites()
            self.spotlight.open_with_url(ws.name, duplicated.url, select_all=False)
            self._reposition_overlays()
            QTimer.singleShot(0, self._refocus_spotlight_caret)
            return

        if action == "close_tab":
            tab = self.active_window_tab()
            if tab is not None:
                self._close_tab_by_id(tab.id)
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

        if action == "hard_reload_active_tab":
            vp = self.active_viewport()
            if vp is not None:
                vp.hard_reload()
            return

        if action == "open_find_bar":
            self.set_overview_visible(False)
            self.find_bar.open_find()
            self._reposition_overlays()
            return

        if action == "find_next":
            vp = self.active_viewport()
            q = self.find_bar.input.text()
            if vp is not None and q:
                vp.find_text(q, backward=False)
            else:
                self.find_bar.open_find()
                self._reposition_overlays()
            return

        if action == "find_prev":
            vp = self.active_viewport()
            q = self.find_bar.input.text()
            if vp is not None and q:
                vp.find_text(q, backward=True)
            else:
                self.find_bar.open_find()
                self._reposition_overlays()
            return

        if action == "zoom_in":
            vp = self.active_viewport()
            if vp is not None:
                factor = vp.zoom_in()
                self._show_toast(f"🔍 {int(round(factor * 100))}%")
            return

        if action == "zoom_out":
            vp = self.active_viewport()
            if vp is not None:
                factor = vp.zoom_out()
                self._show_toast(f"🔍 {int(round(factor * 100))}%")
            return

        if action == "reset_zoom":
            vp = self.active_viewport()
            if vp is not None:
                vp.reset_zoom()
                self._show_toast("🔍 100%")
            return

        if action == "bookmark_current_page":
            self.bookmark_current_page()
            return

        if action == "toggle_fullscreen":
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()
            return

        if action == "toggle_devtools":
            self.toggle_devtools()
            return

        if action == "print_to_pdf":
            self.print_active_tab_to_pdf()
            return

        if action == "toggle_mute_active_tab":
            self.toggle_mute_active_tab()
            return

        if action == "mute_background_tabs":
            self.mute_background_tabs()
            return

        if action == "open_in_system_browser":
            self.open_in_system_browser()
            return

        if action == "open_settings":
            self.set_settings_visible(True)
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
            wtabs = self.window_tabs()
            if self.window_manager is not None and wtabs:
                cur = self.active_window_tab()
                cur_idx = next((i for i, t in enumerate(wtabs) if cur and t.id == cur.id), 0)
                nxt = wtabs[(cur_idx + 1) % len(wtabs)]
                self.service.activate_tab(self._active_workspace_id, nxt.id)
            else:
                self.service.cycle_tab(self._active_workspace_id, +1)
            self._sync_active_workspace_ui(show_toast=False)
            return

        if action == "prev_tab":
            wtabs = self.window_tabs()
            if self.window_manager is not None and wtabs:
                cur = self.active_window_tab()
                cur_idx = next((i for i, t in enumerate(wtabs) if cur and t.id == cur.id), 0)
                prv = wtabs[(cur_idx - 1) % len(wtabs)]
                self.service.activate_tab(self._active_workspace_id, prv.id)
            else:
                self.service.cycle_tab(self._active_workspace_id, -1)
            self._sync_active_workspace_ui(show_toast=False)
            return

        if action.startswith("jump_tab_"):
            idx = int(action.rsplit("_", 1)[-1])
            wtabs = self.window_tabs()
            if self.window_manager is not None and wtabs:
                target = wtabs[-1] if idx == 9 else (wtabs[idx - 1] if 1 <= idx <= len(wtabs) else None)
                if target is not None:
                    self.service.activate_tab(self._active_workspace_id, target.id)
                    self._sync_active_workspace_ui(show_toast=False)
            elif self.service.jump_to_tab_index(self._active_workspace_id, idx) is not None:
                self._sync_active_workspace_ui(show_toast=False)
            return

        if action == "toggle_overview":
            self.set_overview_visible(self.stack.currentIndex() == 0)
            return

        if action == "dismiss_overlay":
            if self.permission_banner.isVisible():
                self.permission_banner.dismiss_as_deny_once()
                return
            if self.find_bar.isVisible():
                self.find_bar.dismiss()
                return
            if self.selection_quick_pill.isVisible():
                self.selection_quick_pill.hide()
                return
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
            if self.downloads_drawer.isVisible():
                self.downloads_drawer.hide()
                return
            if self.spotlight.isVisible():
                self.spotlight.hide()
                return
            if self.shield_toast.isVisible():
                self.shield_toast.hide()
                return
            if self.stack.currentIndex() == 2:
                self.set_settings_visible(False)
                return
            if self.stack.currentIndex() == 1:
                self.set_overview_visible(False)
                return
            self.top_hover.dismiss(self._clock_ms())
            self.right_hover.dismiss(self._clock_ms())
            self.left_hover.dismiss(self._clock_ms())
            self.autoscroll_ctrl.stop_now(self._clock_ms())
            self._autoscroll_timer.stop()
            self._autoscroll_last_tick_ms = None
            self._preview_timer.stop()
            self._pending_preview_tab_id = None
            self.tab_preview_card.hide()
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

        if action == "toggle_downloads":
            self.toggle_downloads_drawer()
            return

        if action == "toggle_ai_popover":
            self.toggle_ai_popover()
            return

        if action == "search_selection_google_side_panel":
            self.search_selection_google_side_panel()
            return

        if action == "read_selection_aloud":
            self.read_selection_aloud()
            return

        if action == "toggle_bubble_mode":
            self.toggle_bubble_mode()
            return

        if action == "detach_active_tab":
            self.detach_tab()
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

    def _sync_top_chrome_margins(self) -> None:
        if self.isFullScreen():
            self._root_layout.setContentsMargins(0, 0, 0, 0)
            self.top_drag_bar.hide()
        else:
            self._root_layout.setContentsMargins(2, 16, 2, 2)
            self.top_drag_bar.show()

    def set_overview_visible(self, visible: bool) -> None:
        self.dismiss_selection_quick_pill()
        if visible:
            self._preview_timer.stop()
            self._pending_preview_tab_id = None
            self.left_hover.reset()
            self.left_tab_rail.hide()
            self.tab_preview_card.hide()
            self.left_nub.hide()
            self._stop_autoscroll_immediately()
            self.bottom_nub.hide()
            self.overview_page.refresh()
            self.stack.setCurrentIndex(1)
            self._reposition_overlays()
            self.overview_page.focus_filter()
        else:
            self.stack.setCurrentIndex(0)
            self._sync_hover_overlays()
            self._reposition_overlays()

    def set_settings_visible(self, visible: bool) -> None:
        """Show or hide the native Settings Page (QStackedWidget Index 2)."""
        self.dismiss_selection_quick_pill()
        if visible:
            self._preview_timer.stop()
            self._pending_preview_tab_id = None
            self.left_hover.reset()
            self.left_tab_rail.hide()
            self.tab_preview_card.hide()
            self.left_nub.hide()
            self._stop_autoscroll_immediately()
            self.bottom_nub.hide()
            self.settings_page.refresh()
            self.stack.setCurrentIndex(2)
            self._sync_side_pane_layout_margins()
            self._reposition_overlays()
        else:
            self.stack.setCurrentIndex(0)
            self._sync_hover_overlays()
            self._reposition_overlays()

    def _pin_active_tab_favorite(self) -> tuple[bool, bool]:
        """Pin the active tab (with cached favicon) into active workspace favorites.

        Returns `(ok, created)`.
        """
        ws = self.active_workspace()
        tab = self.active_window_tab()
        vp = self.active_viewport()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        if not url or url.strip().lower() == "about:blank":
            self._show_toast("⭐ Open a webpage before bookmarking")
            return False, False
        title = (vp.title() if vp is not None else (tab.title if tab else "")) or url
        short_title = title[:32]
        icon_bytes = (
            self.thumbnail_service.get_favicon_bytes(tab.id) if tab is not None else None
        )
        _fav, created = self.service.pin_favorite(
            workspace_id=ws.id,
            title=short_title,
            url=url,
            icon_emoji="",
            favicon_bytes=icon_bytes,
            source_favicon_path=(tab.favicon_path if tab is not None else None),
            data_dir=self.data_dir,
        )
        if self.spotlight.isVisible():
            self._refresh_spotlight_favorites()
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()
        if created:
            self._show_toast(f"⭐ Pinned to {ws.name} Favorites", ws.accent_hex)
        else:
            self._show_toast("⭐ Already pinned", ws.accent_hex)
        return True, created

    def bookmark_current_page(self) -> None:
        """Pin the active tab URL/title + cached favicon to the active workspace's favorites."""
        self._pin_active_tab_favorite()

    def _open_url_from_settings(self, url: str, title: str) -> None:
        ws = self.active_workspace()
        self.service.open_tab(ws.id, url, title)
        self.set_settings_visible(False)
        self._sync_active_workspace_ui(show_toast=False)

    def _apply_runtime_viewport_settings(self) -> None:
        perf = self.settings_service.get_performance()
        clipboard_allowed = self.settings_service.get_permission_default("clipboard") != "deny"
        self.autoscroll_ctrl.set_enabled(self.settings_service.get_autoscroll_enabled())
        self.autoscroll_ctrl.set_max_speed(self.settings_service.get_autoscroll_max_speed())
        if not self.autoscroll_ctrl.enabled:
            self._stop_autoscroll_immediately()
        if not self.settings_service.get_selection_quick_pill_enabled():
            self.dismiss_selection_quick_pill()
        self._update_top_pill_context()
        self._sync_hover_overlays()
        for vp in self._tab_viewports.values():
            apply_fn = getattr(vp, "apply_runtime_settings", None)
            if callable(apply_fn):
                apply_fn(
                    smooth_scrolling=perf.smooth_scrolling,
                    clipboard_enabled=clipboard_allowed,
                )
        if self.side_pane.viewport is not None:
            apply_fn = getattr(self.side_pane.viewport, "apply_runtime_settings", None)
            if callable(apply_fn):
                apply_fn(
                    smooth_scrolling=perf.smooth_scrolling,
                    clipboard_enabled=clipboard_allowed,
                )

    def _on_links_imported(self, message: str) -> None:
        self._refresh_side_apps_popover()
        self._refresh_spotlight_favorites()
        self.overview_page.refresh()
        self._show_toast(message, "#10B981")

    def _on_test_ollama_requested(self) -> None:
        if self.ollama_workers is not None:
            self.ollama_workers.probe_health_async()
        else:
            self.settings_page.set_ollama_status(False)

    def _on_side_pane_permission_requested(
        self,
        origin: str,
        permission_type: str,
        respond: object,
    ) -> None:
        if callable(respond):
            self._handle_permission_request(origin, permission_type, False, respond)

    def _handle_permission_request(
        self,
        origin: str,
        permission_type: str,
        is_ephemeral: bool,
        respond: Callable[[bool], None],
    ) -> None:
        effective = self.permissions_service.evaluate(
            origin,
            permission_type,  # type: ignore[arg-type]
            is_ephemeral=is_ephemeral,
        )
        if effective == "allow":
            respond(True)
            return
        if effective == "deny":
            respond(False)
            return
        self.permission_banner.enqueue_request(
            origin,
            permission_type,  # type: ignore[arg-type]
            is_ephemeral=is_ephemeral,
            respond=respond,
        )
        self._reposition_overlays()

    def _on_permission_decision_made(
        self,
        origin: str,
        permission_type: str,
        allowed: bool,
        persist: bool,
        is_ephemeral: bool,
    ) -> None:
        decision = "allow" if allowed else "deny"
        self.permissions_service.record_decision(
            origin,
            permission_type,  # type: ignore[arg-type]
            decision,  # type: ignore[arg-type]
            persist=persist,
            is_ephemeral=is_ephemeral,
        )
        if self.stack.currentIndex() == 2:
            self.settings_page.refresh_permissions_table()

    def _on_find_requested(self, query: str, backward: bool) -> None:
        vp = self.active_viewport()
        if vp is None:
            return
        if query:
            vp.find_text(query, backward=backward)
        else:
            vp.clear_find()

    def _on_find_closed(self) -> None:
        vp = self.active_viewport()
        if vp is not None:
            vp.clear_find()

    # ------------------------------------------------------------------
    # Pass 7: Downloads Manager & Bottom Auto-Scroll Rail
    # ------------------------------------------------------------------

    def toggle_downloads_drawer(self) -> None:
        if self.downloads_drawer.isVisible():
            self.downloads_drawer.hide()
            self._sync_hover_overlays()
            return
        self._refresh_downloads_ui()
        self.downloads_drawer.show()
        self.downloads_drawer.raise_()
        self._stop_autoscroll_immediately()
        self._reposition_overlays()

    def _refresh_downloads_ui(self) -> None:
        self.downloads_drawer.set_downloads(self.downloads_service.list_downloads())
        self._update_top_pill_context()

    def _on_profile_download_requested(
        self,
        request: object,
        profile_key: str,
        is_ephemeral: bool,
    ) -> None:
        ws_id: int | None = None
        if not profile_key.startswith("side_app_"):
            for ws in self.service.list_workspaces():
                if ws.profile_key == profile_key:
                    ws_id = ws.id
                    break
        self.downloads_service.handle_download_request(
            request,
            workspace_id=ws_id,
            is_ephemeral=is_ephemeral,
        )

    def _on_download_started(self, record: object) -> None:
        name = getattr(record, "filename", "file")
        self._show_toast(f"📥 Downloading {name}")

    def _on_download_finished(self, record: object) -> None:
        state = getattr(record, "state", "")
        name = getattr(record, "filename", "file")
        if state == "completed":
            self._show_toast(f"✅ Downloaded {name}", "#10B981")

    def _on_download_copy_url(self, url: str) -> None:
        self.handoff_service.copy_text_to_clipboard(url)
        self._show_toast("📋 Copied download URL", "#10B981")

    def _is_autoscroll_suppressed(self) -> bool:
        if self.stack.currentIndex() != 0:
            return True
        return any(
            overlay.isVisible()
            for overlay in (
                self.downloads_drawer,
                self.command_palette,
                self.spotlight,
                self.web_memory_drawer,
                self.ai_popover,
                self.capture_popover,
                self.permission_banner,
                self.find_bar,
            )
        )

    def _stop_autoscroll_immediately(self) -> None:
        self.autoscroll_ctrl.reset()
        self._autoscroll_timer.stop()
        self._autoscroll_last_tick_ms = None
        self.autoscroll_rail.hide()

    def _on_autoscroll_tick(self) -> None:
        if (
            self.autoscroll_ctrl.state != AutoScrollState.ACTIVE
            or self._is_autoscroll_suppressed()
        ):
            self._autoscroll_timer.stop()
            self._autoscroll_last_tick_ms = None
            return
        now_ms = self._clock_ms()
        prev_ms = self._autoscroll_last_tick_ms
        self._autoscroll_last_tick_ms = now_ms
        if prev_ms is None:
            return
        dt_s = max(0.0, min(0.05, (now_ms - prev_ms) / 1000.0))
        dy = self.autoscroll_ctrl.speed_px_per_sec * dt_s
        if dy > 0.0:
            vp = self.active_viewport()
            if vp is not None:
                vp.scroll_by(0.0, dy)

    def _ensure_autoscroll_timer(self) -> None:
        if (
            self.autoscroll_ctrl.state == AutoScrollState.ACTIVE
            and not self._is_autoscroll_suppressed()
        ):
            if not self._autoscroll_timer.isActive():
                self._autoscroll_last_tick_ms = self._clock_ms()
                self._autoscroll_timer.start()
        elif self._autoscroll_timer.isActive():
            self._autoscroll_timer.stop()
            self._autoscroll_last_tick_ms = None

    # ------------------------------------------------------------------
    # Side-App Popover & Side Pane
    # ------------------------------------------------------------------

    def _right_rail_reserve_px(self) -> int:
        """Horizontal margin reserved on the right edge so SidePane never overlaps the rail."""
        return self.right_popover.width() + 18

    def _sync_side_pane_layout_margins(self) -> None:
        docked_open = (
            self.stack.currentIndex() == 0
            and self.side_pane.isVisible()
            and not self.side_pane.is_floating
        )
        right_margin = self._right_rail_reserve_px() if docked_open else 0
        self._focus_layout.setContentsMargins(0, 0, right_margin, 0)

    def _refresh_side_apps_popover(self) -> None:
        apps = self.service.list_side_apps()
        active_id = (
            self.side_pane.active_app.id
            if (self.side_pane.isVisible() and self.side_pane.active_app is not None)
            else None
        )
        self.right_popover.set_side_apps(apps, active_id=active_id)
        self._reposition_overlays()

    def _on_right_rail_side_app_clicked(self, side_app_id: int) -> None:
        if (
            self.side_pane.isVisible()
            and self.side_pane.active_app is not None
            and self.side_pane.active_app.id == side_app_id
        ):
            self.close_side_pane()
            return
        self.open_side_app(side_app_id)

    def open_side_app(self, side_app_id: int) -> None:
        app = self.service.get_side_app(side_app_id)
        if app is None:
            return
        self.dismiss_selection_quick_pill()
        self.set_overview_visible(False)
        self.side_pane.load_side_app(app)
        self.side_pane.show()
        self._sync_side_pane_layout_margins()
        self._refresh_side_apps_popover()
        self._sync_hover_overlays()

    def close_side_pane(self) -> None:
        if self.side_pane.isVisible():
            self.side_pane.hide()
        self._sync_side_pane_layout_margins()
        self.right_hover.dismiss(self._clock_ms())
        self._refresh_side_apps_popover()
        self._sync_hover_overlays()

    def _on_side_pane_closed(self) -> None:
        self.close_side_pane()

    def toggle_side_pane(self) -> None:
        if self.side_pane.isVisible():
            self.close_side_pane()
            return
        if self.side_pane.active_app is not None:
            self.open_side_app(self.side_pane.active_app.id)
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
        tab = self.active_window_tab()
        vp = self.active_viewport()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        title = vp.title() if vp is not None else (tab.title if tab else "Pinned App")
        short_title = title[:24] if title else "Pinned App"
        icon_bytes = (
            self.thumbnail_service.get_favicon_bytes(tab.id) if tab is not None else None
        )
        created = self.service.pin_side_app(
            title=short_title,
            url=url,
            icon_emoji="",
            view_mode="mobile",
            favicon_bytes=icon_bytes,
            source_favicon_path=(tab.favicon_path if tab is not None else None),
            data_dir=self.data_dir,
        )
        self.open_side_app(created.id)
        self._show_toast(f"Pinned Side-App: {created.title}")

    def _on_right_rail_copy_url(self, url: str) -> None:
        self.handoff_service.copy_text_to_clipboard(url)
        self._show_toast("📋 Copied Side-App URL", "#10B981")

    def _on_right_rail_context_menu_closed(self) -> None:
        self.right_hover.unlock_focus(self._clock_ms(), start_exit_grace=True)
        self._ensure_hover_timer()

    def unpin_side_app(self, side_app_id: int) -> None:
        was_active = (
            self.side_pane.active_app is not None
            and self.side_pane.active_app.id == side_app_id
        )
        deleted = self.service.delete_side_app(side_app_id, data_dir=self.data_dir)
        if deleted is None:
            return
        if was_active:
            self.side_pane.dispose_viewport()
            self.side_pane._active_app = None
            self.close_side_pane()
        else:
            self._refresh_side_apps_popover()
        if self.stack.currentIndex() == 2:
            self.settings_page.refresh_export_counts()
        self._show_toast(f"Deleted '{deleted.title}' from Right Sidebar")

    delete_side_app = unpin_side_app

    def _on_side_pane_icon_changed(self, side_app_id: int, icon_bytes: bytes) -> None:
        updated = self.service.update_side_app_favicon(
            side_app_id,
            icon_bytes,
            data_dir=self.data_dir,
        )
        if updated is not None:
            if (
                self.side_pane.active_app is not None
                and self.side_pane.active_app.id == side_app_id
            ):
                self.side_pane._active_app = updated
            self._refresh_side_apps_popover()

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
        self._sync_side_pane_layout_margins()
        self._sync_hover_overlays()
        self._reposition_overlays()

    def _open_url_from_side_pane(self, url: str, title: str) -> None:
        ws = self.active_workspace()
        self.service.open_tab(ws.id, url, title)
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=False)

    # ------------------------------------------------------------------
    # Overview & Spotlight Handlers
    # ------------------------------------------------------------------

    def _refocus_spotlight_caret(self) -> None:
        """Re-assert URL input focus after QtWebEngineView mounts so the caret stays visible."""
        if self.spotlight.isVisible() and not self.spotlight.input.hasFocus():
            self.spotlight.focus_input(select_all=False)

    def _refresh_spotlight_favorites(self) -> None:
        ws = self.active_workspace()
        ws_favs = self.service.list_workspace_favorites(ws.id)
        global_favs = self.service.list_global_favorites()
        self.spotlight.set_favorites(ws.name, ws_favs, global_favs)
        self._reposition_overlays()

    def _on_spotlight_submitted(self, raw_query: str) -> None:
        normalized = normalize_url_input(raw_query)
        ws = self.active_workspace()
        tab = self.active_window_tab()
        if tab is None:
            tab = self.service.open_tab(ws.id, normalized, normalized)
        self.set_overview_visible(False)
        vp = self._ensure_tab_viewport(ws, tab.id, normalized)
        self._viewport_stack.setCurrentWidget(vp.widget())
        vp.load_url(normalized)
        self.service.update_tab_navigation(tab.id, url=normalized)
        self._update_top_pill_context()

    def _on_spotlight_favorite_clicked(self, url: str) -> None:
        self._on_spotlight_submitted(url)

    def _on_spotlight_favorite_open_new_tab(self, url: str) -> None:
        ws = self.active_workspace()
        self.service.open_tab_adjacent(ws.id, url, url)
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=False)

    def _on_spotlight_pin_current(self) -> None:
        self._pin_active_tab_favorite()
        if self.spotlight.isVisible() and not self.spotlight.input.hasFocus():
            self.spotlight.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _on_spotlight_favorite_toggle_scope(self, favorite_id: int) -> None:
        ws = self.active_workspace()
        updated = self.service.toggle_favorite_scope(favorite_id, ws.id)
        if updated is None:
            return
        self._refresh_spotlight_favorites()
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()
        dest = "Global" if updated.workspace_id is None else ws.name
        self._show_toast(f"Moved favorite to {dest}", ws.accent_hex)

    def _on_spotlight_favorite_copy_url(self, url: str) -> None:
        self.handoff_service.copy_text_to_clipboard(url)
        self._show_toast("📋 Copied Favorite URL", "#10B981")

    def _on_spotlight_favorite_unpin(self, favorite_id: int) -> None:
        removed = self.service.remove_favorite(favorite_id, data_dir=self.data_dir)
        if not removed:
            return
        self._refresh_spotlight_favorites()
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()
        elif self.stack.currentIndex() == 2:
            self.settings_page.refresh_export_counts()
        self._show_toast("🗑️ Unpinned Favorite")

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

    def _close_tab_by_id(self, tab_id: int) -> None:
        self._dispose_tab_viewport(tab_id)
        self.thumbnail_service.discard_tab(tab_id)
        self.service.close_tab(tab_id)
        if self.window_manager is not None:
            self.window_manager.release_tab_claim(tab_id)  # type: ignore[union-attr]
        if self.tab_preview_card.current_tab_id == tab_id:
            self.hide_tab_preview_immediately()
        if (
            self.window_manager is not None
            and self.window_id != self.window_manager.primary_window_id  # type: ignore[union-attr]
            and not self.window_tabs()
        ):
            self.close_as_empty_transfer_source()
            return
        self._sync_active_workspace_ui(show_toast=False)
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()

    def _on_overview_close_tab(self, tab_id: int) -> None:
        self._close_tab_by_id(tab_id)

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
        self.thumbnail_service.discard_workspace(workspace_id)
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
        tab = self.active_window_tab()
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

    def on_ad_blocked(self, first_party_host: str) -> None:
        """Queued counter slot for blocked ad/tracker subresources (never fires ShieldBlockedToast)."""
        host = (first_party_host or "").strip().lower()
        if not host:
            return
        self._adblock_counts[host] = self._adblock_counts.get(host, 0) + 1
        active_vp = self.active_viewport()
        active_host = extract_hostname(active_vp.current_url()) if active_vp is not None else ""
        if active_host and active_host == host:
            self._update_top_pill_context()

    def toggle_adblock_for_active_site(self) -> None:
        if not self.shield_service.is_adblock_enabled():
            self._show_toast("🚫 Ad-Blocker is OFF globally (enable in Settings)")
            return
        vp = self.active_viewport()
        tab = self.active_window_tab()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        host = extract_hostname(url)
        if not host:
            self._show_toast("🚫 Navigate to an http(s) site first")
            return
        bypassed = self.shield_service.toggle_site_adblock_bypass(host)
        self._update_top_pill_context()
        self._show_toast(
            f"🚫 Ad-Blocker PAUSED on {host}" if bypassed else f"🚫 Ad-Blocker ON for {host}",
            "#F59E0B" if bypassed else "#10B981",
        )

    # ------------------------------------------------------------------
    # Pass 8: Window Routing / Popups, Tab Audio, DevTools, PDF & Escape Hatch
    # ------------------------------------------------------------------

    @property
    def open_popup_count(self) -> int:
        return len(self._popup_dialogs)

    @property
    def devtools_window(self) -> DevToolsWindow | None:
        return self._devtools_window

    def _on_viewport_create_window(self, opener_tab_id: int, kind: str) -> object | None:
        opener_tab = self.service.repo.get_tab(opener_tab_id)
        if opener_tab is None:
            ws = self.active_workspace()
        else:
            ws = self.service.get_workspace(opener_tab.workspace_id) or self.active_workspace()

        route = route_window_open(
            kind,  # type: ignore[arg-type]
            open_popup_count=len(self._popup_dialogs),
            max_popups=DEFAULT_MAX_POPUPS,
        )
        if route == "OPEN_FOREGROUND_TAB":
            new_tab = self.service.open_tab_adjacent(ws.id, "about:blank", "New Tab", activate=True)
            self._register_new_tab_owner(new_tab)
            new_vp = self._ensure_tab_viewport(ws, new_tab.id, "about:blank")
            if ws.id == self._active_workspace_id:
                self._sync_active_workspace_ui(show_toast=False)
            if self.stack.currentIndex() == 1:
                self.overview_page.refresh()
            return new_vp.native_page()

        if route == "OPEN_BACKGROUND_TAB":
            new_tab = self.service.open_tab_adjacent(
                ws.id,
                "about:blank",
                "New Tab",
                activate=False,
            )
            self._register_new_tab_owner(new_tab)
            new_vp = self._ensure_tab_viewport(ws, new_tab.id, "about:blank")
            if ws.id == self._active_workspace_id:
                self.refresh_left_tab_rail()
            if self.stack.currentIndex() == 1:
                self.overview_page.refresh()
            return new_vp.native_page()

        if route == "OPEN_POPUP_DIALOG":
            popup = PopupDialog(
                self.viewport_factory,
                opener_profile_key=ws.profile_key,
                opener_is_ephemeral=(ws.kind == "ephemeral"),
                opener_view_mode="desktop",
                parent=None,
            )
            popup.promote_requested.connect(self._on_popup_promote_requested)
            popup.permission_requested.connect(self._handle_permission_request)
            popup.closed.connect(self._on_popup_closed)
            self._popup_dialogs.append(popup)
            popup.show()
            popup.raise_()
            return popup.viewport.native_page()

        self._show_toast("🪟 Popup limit reached (6 max)", "#F59E0B")
        return None

    def _on_popup_promote_requested(self, url: str, title: str) -> None:
        ws = self.active_workspace()
        self.service.open_tab(ws.id, url, title or url)
        self.set_overview_visible(False)
        self._sync_active_workspace_ui(show_toast=False)

    def _on_popup_closed(self, popup: object) -> None:
        if popup in self._popup_dialogs:
            self._popup_dialogs.remove(popup)  # type: ignore[arg-type]

    def _get_tab_audio_state(self, tab_id: int) -> tuple[bool, bool]:
        vp = self._tab_viewports.get(tab_id)
        if vp is None:
            return False, False
        return bool(vp.is_audible()), bool(vp.is_muted())

    def _on_viewport_audible_changed(self, tab_id: int, _audible: bool) -> None:
        self.refresh_left_tab_rail()
        self._refresh_bubble_state()
        if (
            self.tab_preview_card.isVisible()
            and self.tab_preview_card.current_tab_id == tab_id
        ):
            self.show_tab_preview(tab_id)
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()

    def toggle_mute_tab(self, tab_id: int) -> bool:
        vp = self._tab_viewports.get(tab_id)
        if vp is None:
            return False
        next_muted = not vp.is_muted()
        vp.set_muted(next_muted)
        self.refresh_left_tab_rail()
        self._refresh_bubble_state()
        if (
            self.tab_preview_card.isVisible()
            and self.tab_preview_card.current_tab_id == tab_id
        ):
            self.show_tab_preview(tab_id)
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()
        self._show_toast("🔇 Tab muted" if next_muted else "🔊 Tab unmuted")
        return next_muted

    def toggle_mute_active_tab(self) -> bool:
        tab = self.active_window_tab()
        if tab is None:
            return False
        return self.toggle_mute_tab(tab.id)

    def mute_background_tabs(self) -> int:
        active_tab = self.active_window_tab()
        active_id = active_tab.id if active_tab is not None else None
        muted_count = 0
        for tid, vp in self._tab_viewports.items():
            if tid == active_id:
                continue
            if vp.is_audible() and not vp.is_muted():
                vp.set_muted(True)
                muted_count += 1
        self.refresh_left_tab_rail()
        if self.stack.currentIndex() == 1:
            self.overview_page.refresh()
        if muted_count > 0:
            self._show_toast(f"🔇 Muted {muted_count} background tab(s)")
        else:
            self._show_toast("🔊 No audible background tabs")
        return muted_count

    def toggle_devtools(self) -> None:
        if self._devtools_window is not None and self._devtools_window.isVisible():
            self._devtools_window.close()
            return
        if self._devtools_window is None:
            self._devtools_window = DevToolsWindow(parent=None)
        ws = self.active_workspace()
        tab = self.active_window_tab()
        vp = self.active_viewport()
        self._devtools_window.attach_to_viewport(vp, tab.title if tab is not None else "")
        self._devtools_window.show()
        self._devtools_window.raise_()

    def print_active_tab_to_pdf(self) -> Path | None:
        vp = self.active_viewport()
        if vp is None:
            self._show_toast("🖨️ Open a tab before printing to PDF")
            return None
        ws = self.active_workspace()
        tab = self.active_window_tab()
        url = vp.current_url() or (tab.url if tab else "about:blank")
        raw_title = (vp.title() or (tab.title if tab else "") or "page").strip()
        stem = sanitize_filename(raw_title, fallback="page")
        if not stem.lower().endswith(".pdf"):
            stem = f"{stem}.pdf"
        from src.services.downloads_service import resolve_unique_path

        dest_dir = self.downloads_service.target_directory()
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = resolve_unique_path(dest_dir, stem)
        is_ephemeral = ws.kind == "ephemeral"

        def _on_printed(ok: bool) -> None:
            if not ok:
                self._show_toast("🖨️ PDF export failed", "#FF4D2E")
                return
            self.downloads_service.register_completed_file(
                dest_path,
                url=url,
                workspace_id=ws.id,
                is_ephemeral=is_ephemeral,
                mime_type="application/pdf",
            )
            self._show_toast(f"📄 Saved {dest_path.name} (Ctrl+J)", "#10B981")

        vp.print_to_pdf(str(dest_path), _on_printed)
        return dest_path

    def open_in_system_browser(self) -> bool:
        vp = self.active_viewport()
        tab = self.active_window_tab()
        url = vp.current_url() if vp is not None else (tab.url if tab else "about:blank")
        if not is_safe_external_url(url):
            self._show_toast("🌐 Only http(s) pages can open in system browser", "#F59E0B")
            return False
        launched = bool(self._external_url_launcher(url))
        self._show_toast(
            "🌐 Opened in system browser" if launched else "🌐 Failed to open system browser",
            "#10B981" if launched else "#FF4D2E",
        )
        return launched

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

    # ------------------------------------------------------------------
    # Selection Quick-Pill, Highlighted-Text AI & Side Panel Google Search
    # ------------------------------------------------------------------

    def dismiss_selection_quick_pill(self) -> None:
        if self.selection_quick_pill.isVisible():
            self.selection_quick_pill.hide()

    def handle_global_mouse_press(self, global_x: int, global_y: int) -> None:
        if not self.selection_quick_pill.isVisible():
            return
        local_pt = self.mapFromGlobal(QPoint(global_x, global_y))
        if not self.selection_quick_pill.geometry().contains(local_pt):
            self.selection_quick_pill.hide()

    def on_selection_quick_pill_requested(
        self,
        selected_text: str,
        anchor_global: tuple[int, int],
    ) -> None:
        if not self.settings_service.get_selection_quick_pill_enabled():
            self.dismiss_selection_quick_pill()
            return
        cleaned = normalize_selection_text(selected_text)
        if len(cleaned) < 2:
            self.dismiss_selection_quick_pill()
            return
        anchor_local = self.mapFromGlobal(QPoint(anchor_global[0], anchor_global[1]))
        bounds = QRect(8, 20, max(120, self.width() - 16), max(80, self.height() - 28))
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            local_tl = self.mapFromGlobal(avail.topLeft())
            local_br = self.mapFromGlobal(avail.bottomRight())
            avail_local = QRect(local_tl, local_br)
            clipped = bounds.intersected(avail_local)
            if clipped.isValid():
                bounds = clipped
        self.selection_quick_pill.show_for(cleaned, anchor_local, anchor_global, bounds)

    def speak_text_aloud(self, text: str) -> TtsDispatchResult:
        """Send text to external TTS/STT overlay via `--speak-stdin` and show toast feedback."""
        self.dismiss_selection_quick_pill()
        result = self.tts_bridge_service.speak_text(text)
        if result.ok:
            self._show_toast("🔊 Sent to TTS/STT", "#10B981")
        elif not result.configured:
            self._show_toast("Configure TTS/STT path in Settings (Ctrl+,)", "#F59E0B")
        else:
            self._show_toast(result.message, "#F59E0B")
        return result

    def read_selection_aloud(self) -> None:
        vp = self.active_viewport()
        if vp is None:
            self._show_toast("Highlight text first to read aloud.", "#F59E0B")
            return
        vp.extract_selection_text(self.speak_text_aloud)

    def search_selection_google_side_panel(self) -> None:
        vp = self.active_viewport()
        if vp is None:
            self._show_toast("🔍 Highlight text first to search Google in Side Panel")
            return
        vp.extract_selection_text(self._on_shortcut_google_selection_ready)

    def _on_shortcut_google_selection_ready(self, raw_selection: str) -> None:
        cleaned = normalize_selection_text(raw_selection)
        if not cleaned:
            self._show_toast("🔍 Highlight text first to search Google in Side Panel")
            return
        self.open_google_search_in_side_panel(cleaned)

    def open_google_search_in_side_panel(self, selected_text: str) -> None:
        """Open Google Search for highlighted text in the Right Side Panel (rail stays visible)."""
        cleaned = normalize_selection_text(selected_text)
        if not cleaned:
            self._show_toast("🔍 Highlight text first to search Google in Side Panel")
            return
        try:
            url = build_google_search_url(cleaned)
        except ValueError:
            self._show_toast("🔍 Highlight text first to search Google in Side Panel")
            return
        self.dismiss_selection_quick_pill()
        if self.stack.currentIndex() != 0:
            self.stack.setCurrentIndex(0)
        compact = " ".join(cleaned.split())
        snippet = compact if len(compact) <= 28 else compact[:25] + "…"
        self.side_pane.open_adhoc_url(url, f"🔍 Google: {snippet}", prefer_mobile=True)
        self.side_pane.show()
        self._sync_side_pane_layout_margins()
        self._refresh_side_apps_popover()
        self._sync_hover_overlays()
        self._reposition_overlays()

    def toggle_ai_popover(self) -> None:
        if self.ai_popover.isVisible():
            self.ai_popover.hide()
            if self.ollama_workers is not None:
                self.ollama_workers.cancel_active_action()
            return
        vp = self.active_viewport()
        if vp is None:
            self.on_ai_context_action("summarize_page", None, None)
            return

        def _on_selection_for_toggle(raw_sel: str) -> None:
            cleaned = normalize_selection_text(raw_sel)
            if cleaned:
                self.on_ai_context_action("explain_selection", cleaned, None)
            else:
                default_aid = (
                    self.ai_popover.active_action_id
                    if self.ai_popover.active_action_id in PAGE_ACTION_ORDER
                    else "summarize_page"
                )
                self.on_ai_context_action(default_aid, None, None)

        vp.extract_selection_text(_on_selection_for_toggle)

    def on_ai_context_action(
        self,
        action_id: str,
        selected_text: str | None,
        anchor_global_pos: tuple[int, int] | None = None,
        *,
        bypass_cache: bool = False,
    ) -> None:
        """Open AIPopover in Selection Mode (with per-chip cache) or Page Mode."""
        self.dismiss_selection_quick_pill()
        cleaned = normalize_selection_text(selected_text or "")
        if cleaned:
            self.ai_popover.enter_selection_mode(cleaned, anchor_global_pos=anchor_global_pos)
            if not bypass_cache:
                cached = self.ai_popover.get_cached_result(cleaned, action_id)
                if cached is not None:
                    self._last_ai_action_id = action_id
                    self._last_ai_selected_text = cleaned
                    if self.ollama_workers is not None:
                        self.ollama_workers.cancel_active_action()
                    self.ai_popover.show_result(action_id, cached, "selection (cached)")
                    self._reposition_overlays()
                    return
            self.on_ai_action_requested(action_id, cleaned, is_selection_mode=True)
            return

        self.ai_popover.enter_page_mode()
        self.on_ai_action_requested(action_id, None, is_selection_mode=False)

    def on_ai_action_requested(
        self,
        action_id: str,
        explicit_selected_text: str | None = None,
        *,
        is_selection_mode: bool = False,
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
            cleaned = normalize_selection_text(explicit_selected_text)
            self.ai_popover.show_loading(action_id, "selection")
            self._reposition_overlays()
            req_id = self.ollama_workers.submit_action(
                spec,
                cleaned,
                page_title=page_title,
                page_url=page_url,
            )
            if is_selection_mode and cleaned:
                self._inflight_ai_context[req_id] = (cleaned, action_id)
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

    def _on_ai_popover_dismissed(self) -> None:
        self._inflight_ai_context.clear()
        if self.ollama_workers is not None:
            self.ollama_workers.cancel_active_action()

    def _on_ai_popover_action_requested(self, action_id: str) -> None:
        if self.ai_popover.mode == "selection" and self.ai_popover.selection_snapshot:
            self.on_ai_context_action(
                action_id,
                self.ai_popover.selection_snapshot,
                self.ai_popover.anchor_global_pos,
            )
            return
        self.on_ai_action_requested(action_id, None)

    def _on_ai_rerun_requested(self) -> None:
        if self.ai_popover.mode == "selection" and self.ai_popover.selection_snapshot:
            self.ai_popover.invalidate_cached_result(
                self.ai_popover.selection_snapshot,
                self._last_ai_action_id,
            )
            self.on_ai_context_action(
                self._last_ai_action_id,
                self.ai_popover.selection_snapshot,
                self.ai_popover.anchor_global_pos,
                bypass_cache=True,
            )
            return
        self.on_ai_action_requested(self._last_ai_action_id, self._last_ai_selected_text)

    def _on_ollama_health_updated(self, status: object) -> None:
        if isinstance(status, OllamaHealthStatus):
            self._ollama_online = status.online
            self.ai_popover.set_online_status(status.online, models=status.models)
            self.settings_page.set_ollama_status(status.online, models=status.models)
            self._update_top_pill_context()

    def _on_ollama_action_completed(self, req_id: int, result: object) -> None:
        ctx = self._inflight_ai_context.pop(req_id, None)
        if not isinstance(result, ActionExecutionResult):
            return
        self._ollama_online = True
        self.ai_popover.set_online_status(True)
        source_label = ""
        if ctx is not None:
            snap, aid = ctx
            if self.ai_popover.mode == "selection" and self.ai_popover.selection_snapshot == snap:
                self.ai_popover.store_cached_result(snap, aid, result.display_text)
                source_label = "selection"
        self.ai_popover.show_result(result.action_id, result.display_text, source_label)
        self._update_top_pill_context()
        self._reposition_overlays()

    def _on_ollama_action_failed(self, req_id: int, action_id: str, error_msg: str) -> None:
        self._inflight_ai_context.pop(req_id, None)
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
        tab = self.active_window_tab()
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
            new_ext_tab = self.service.open_tab(target_ws.id, request.url, request.url)
            self._register_new_tab_owner(new_ext_tab)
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
            ("cmd:settings", "⚙️", "Open Settings", "Ctrl+, · GPU, permissions, privacy & AI", "open_settings"),
            ("cmd:downloads", "📥", "Open Downloads", "Ctrl+J · View active and recent downloads", "toggle_downloads"),
            ("cmd:google_side_search", "🔍", "Search Selection on Google (Side Panel)", "Ctrl+Alt+G · Open highlighted text in Right Side Panel", "search_selection_google_side_panel"),
            ("cmd:read_aloud_tts", "🔊", "Read Selection Aloud (TTS/STT)", "Ctrl+Alt+T · Send highlighted text to TTS/STT", "read_selection_aloud"),
            ("cmd:detach_tab", "↗", "Detach Current Tab", "Alt+Shift+D · Move active tab into a new window", "detach_active_tab"),
            ("cmd:toggle_bubble", "🫧", "Collapse Window to Bubble", "Alt+B · Single-tab floating favicon bubble", "toggle_bubble_mode"),
            ("cmd:devtools", "🛠️", "Toggle DevTools", "F12 · Inspect active tab", "toggle_devtools"),
            ("cmd:print_pdf", "🖨️", "Print Page to PDF", "Ctrl+P · Save PDF in Downloads", "print_to_pdf"),
            ("cmd:open_external", "🌐", "Open in System Browser", "Ctrl+Alt+E · Open current http(s) URL externally", "open_in_system_browser"),
            ("cmd:mute_bg", "🔇", "Mute Background Tabs", "Alt+Shift+M · Mute all other audible tabs", "mute_background_tabs"),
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
        if self.window_manager is not None:
            self.window_manager.quit_all()  # type: ignore[union-attr]
        else:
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
    # Left Tab Rail & Preview Card
    # ------------------------------------------------------------------

    def refresh_left_tab_rail(self) -> None:
        """Rebuild LeftTabRail icon tiles for the tabs owned by THIS window."""
        if self._tab_drag_in_progress:
            self._rail_refresh_deferred = True
            return
        ws = self.active_workspace()
        tabs = self.window_tabs()
        active_tab = self.active_window_tab()
        self.left_tab_rail.set_tabs(
            tabs,
            active_tab.id if active_tab is not None else None,
            self.thumbnail_service.get_favicon_bytes,
            self._get_tab_audio_state,
            is_ephemeral=(ws.kind == "ephemeral"),
            can_detach=can_detach_tab(len(tabs)),
            payload_factory=self.build_tab_transfer_payload,
        )
        self.top_pill.set_bubble_available(can_enter_bubble_mode(len(tabs)))
        if (
            self.tab_preview_card.isVisible()
            and self.tab_preview_card.current_tab_id is not None
            and all(t.id != self.tab_preview_card.current_tab_id for t in tabs)
        ):
            self.tab_preview_card.hide()
        self._reposition_overlays()

    def build_tab_transfer_payload(self, tab_id: int | None = None) -> DetachedTabTransferPayload | None:
        """Build a drag-and-drop transfer payload for `tab_id` (or this window's active tab)."""
        tab = (
            self.service.repo.get_tab(tab_id)
            if tab_id is not None
            else self.active_window_tab()
        )
        if tab is None:
            return None
        ws = self.service.get_workspace(tab.workspace_id) or self.active_workspace()
        vp = self._tab_viewports.get(tab.id)
        is_audible, is_muted = self._get_tab_audio_state(tab.id)
        return DetachedTabTransferPayload(
            source_window_id=self.window_id,
            tab_id=tab.id,
            workspace_id=ws.id,
            is_ephemeral=(ws.kind == "ephemeral"),
            url=(vp.current_url() if vp is not None else "") or tab.url or "about:blank",
            title=(vp.title() if vp is not None else "") or tab.title or "",
            favicon_path=tab.favicon_path or "",
            thumbnail_path=tab.thumbnail_path or "",
            is_muted=is_muted,
            is_audible=is_audible,
        )

    def detach_tab(self, tab_id: int | None = None) -> object | None:
        """Detach `tab_id` (or active tab) into a new top-level MainWindow via WindowManager."""
        wtabs = self.window_tabs()
        if not can_detach_tab(len(wtabs)):
            self._show_toast("Single-tab window — use Bubble Mode (Alt+B)", "#F59E0B")
            return None
        if self.window_manager is None:
            self._show_toast("Detach requires multi-window manager", "#F59E0B")
            return None
        target_tab_id = tab_id
        if target_tab_id is None:
            active = self.active_window_tab()
            target_tab_id = active.id if active is not None else None
        if target_tab_id is None:
            return None
        return self.window_manager.detach_tab(self.window_id, target_tab_id)  # type: ignore[union-attr]

    def set_external_drag_target(self, active: bool) -> None:
        """Reveal or collapse LeftTabRail with glowing border during a sibling window tab drag."""
        self._external_drag_target = bool(active)
        self.left_tab_rail.set_drag_target_highlight(self._external_drag_target)
        if self._external_drag_target:
            self.refresh_left_tab_rail()
            self.left_tab_rail.show()
            self.left_tab_rail.raise_()
            self._reposition_overlays()
        else:
            self._sync_hover_overlays()

    def left_tab_rail_global_rect(self) -> QRect:
        """Return LeftTabRail geometry in global screen coordinates."""
        top_left = self.left_tab_rail.mapToGlobal(QPoint(0, 0))
        return QRect(top_left, self.left_tab_rail.size())

    def _dispose_drag_ghost(self) -> None:
        if self._drag_ghost is not None:
            ghost = self._drag_ghost
            self._drag_ghost = None
            ghost.dispose()

    def _on_left_rail_drag_started(self, tab_id: int, global_pos: object = None) -> None:
        self._tab_drag_in_progress = True
        self._rail_refresh_deferred = False
        self.left_hover.lock_focus()
        self.hide_tab_preview_immediately()

        tab = self.service.repo.get_tab(tab_id)
        ws = self.active_workspace()
        if tab is not None:
            self._dispose_drag_ghost()
            ghost = DragGhostBubble(
                tab=tab,
                accent_hex=ws.accent_hex,
                favicon_bytes=self.thumbnail_service.get_favicon_bytes(tab.id),
            )
            pt = global_pos if isinstance(global_pos, QPoint) else QCursor.pos()
            ghost.move_centered_on(pt)
            ghost.show()
            ghost.raise_()
            self._drag_ghost = ghost

        if self.window_manager is not None:
            self.window_manager.notify_tab_drag_started(  # type: ignore[union-attr]
                self.window_id,
                ws.kind == "ephemeral",
            )

    def _on_left_rail_drag_moved(self, _tab_id: int, global_pos: object) -> None:
        if not isinstance(global_pos, QPoint):
            return
        if self._drag_ghost is not None:
            self._drag_ghost.move_centered_on(global_pos)
        if self.window_manager is not None:
            self.window_manager.handle_tab_drag_move(  # type: ignore[union-attr]
                self.window_id,
                self.active_workspace().kind == "ephemeral",
                global_pos,
            )

    def _on_left_rail_drag_finished(
        self,
        tab_id: int,
        drop_global_pos: object = None,
    ) -> None:
        self._dispose_drag_ghost()
        self._tab_drag_in_progress = False
        self.left_hover.unlock_focus(self._clock_ms(), start_exit_grace=True)
        self._ensure_hover_timer()
        if self.window_manager is not None:
            self.window_manager.notify_tab_drag_finished()  # type: ignore[union-attr]
        if isinstance(drop_global_pos, QPoint):
            if self.window_manager is not None:
                self.window_manager.handle_tab_drag_drop(  # type: ignore[union-attr]
                    self.window_id,
                    tab_id,
                    drop_global_pos,
                )
            elif can_enter_bubble_mode(len(self.window_tabs())):
                fg = self.frameGeometry()
                rq = self.left_tab_rail_global_rect()
                if should_tear_off_tab(
                    (drop_global_pos.x(), drop_global_pos.y()),
                    (fg.x(), fg.y(), fg.width(), fg.height()),
                    (rq.x(), rq.y(), rq.width(), rq.height()),
                ):
                    self.enter_bubble_mode(
                        preferred_origin=(
                            drop_global_pos.x() - BUBBLE_SIZE // 2,
                            drop_global_pos.y() - BUBBLE_SIZE // 2,
                        )
                    )
        if self._rail_refresh_deferred:
            self._rail_refresh_deferred = False
            self.refresh_left_tab_rail()

    def _on_left_rail_tab_dropped(self, payload: object, insert_index: int) -> None:
        if (
            self.window_manager is not None
            and isinstance(payload, DetachedTabTransferPayload)
        ):
            self.window_manager.reattach_tab(  # type: ignore[union-attr]
                payload,
                self.window_id,
                insert_index,
            )

    def _on_left_rail_context_menu_closed(self) -> None:
        self.left_hover.unlock_focus(self._clock_ms(), start_exit_grace=True)
        self._ensure_hover_timer()

    def hide_tab_preview_immediately(self) -> None:
        self._preview_timer.stop()
        self._pending_preview_tab_id = None
        self.tab_preview_card.hide()

    def _refresh_bubble_state(self) -> None:
        if self._bubble_window is None:
            return
        tab = self.active_window_tab()
        if tab is None:
            return
        ws = self.active_workspace()
        is_audible, is_muted = self._get_tab_audio_state(tab.id)
        self._bubble_window.update_state(
            tab,
            ws.accent_hex,
            self.thumbnail_service.get_favicon_bytes(tab.id),
            self.thumbnail_service.get_thumbnail_bytes(tab.id),
            is_audible=is_audible,
            is_muted=is_muted,
        )

    def dispose_bubble_only(self) -> None:
        """Close and destroy the floating bubble without restoring MainWindow."""
        if self._bubble_window is not None:
            bubble = self._bubble_window
            self._bubble_window = None
            bubble.dispose()

    def enter_bubble_mode(
        self,
        *,
        preferred_origin: tuple[int, int] | None = None,
    ) -> bool:
        """Collapse this single-tab window into a 56x56 FloatingFaviconBubble."""
        wtabs = self.window_tabs()
        if not can_enter_bubble_mode(len(wtabs)):
            self._show_toast("Bubble Mode requires a single tab in this window", "#F59E0B")
            return False
        if self.is_bubbled:
            return True

        tab = wtabs[0]
        ws = self.active_workspace()
        self._capture_tab_thumbnail(tab.id)

        self._pre_bubble_maximized = self.isMaximized()
        self._pre_bubble_fullscreen = self.isFullScreen()
        self._pre_bubble_geometry = QRect(self.geometry())

        # Hide all transient overlays cleanly before hiding MainWindow
        for overlay in (
            self.spotlight,
            self.selection_quick_pill,
            self.ai_popover,
            self.downloads_drawer,
            self.command_palette,
            self.web_memory_drawer,
            self.capture_popover,
            self.tab_preview_card,
            self.left_tab_rail,
            self.top_pill,
        ):
            overlay.hide()
        self.hide_tab_preview_immediately()

        if preferred_origin is not None:
            screen = (
                QGuiApplication.screenAt(QPoint(preferred_origin[0], preferred_origin[1]))
                or self.screen()
                or QGuiApplication.primaryScreen()
            )
            desired_x, desired_y = preferred_origin
        else:
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                desired_x = avail.x() + avail.width() - BUBBLE_SIZE - 24
                desired_y = avail.y() + avail.height() - BUBBLE_SIZE - 80
            else:
                desired_x = 1200
                desired_y = 584

        if screen is not None:
            avail = screen.availableGeometry()
            avail_rect = (avail.x(), avail.y(), avail.width(), avail.height())
        else:
            avail_rect = (0, 0, 1280, 720)

        existing_origins = (
            self.window_manager.existing_bubble_origins(self.window_id)  # type: ignore[union-attr]
            if self.window_manager is not None
            else []
        )
        bx, by = cascade_bubble_origin(
            desired_x,
            desired_y,
            BUBBLE_SIZE,
            existing_origins,
            avail_rect,
        )

        is_audible, is_muted = self._get_tab_audio_state(tab.id)
        bubble = FloatingFaviconBubble(
            window_id=self.window_id,
            tab=tab,
            accent_hex=ws.accent_hex,
            favicon_bytes=self.thumbnail_service.get_favicon_bytes(tab.id),
            thumb_bytes=self.thumbnail_service.get_thumbnail_bytes(tab.id),
            is_audible=is_audible,
            is_muted=is_muted,
        )
        bubble.restore_requested.connect(self.restore_from_bubble)
        bubble.close_window_requested.connect(self._on_bubble_close_window_requested)
        bubble.mute_toggled.connect(self.toggle_mute_active_tab)
        bubble.copy_url_requested.connect(self._on_preview_copy_url)
        bubble.drag_started.connect(self._on_bubble_drag_started)
        bubble.drag_moved.connect(self._on_bubble_drag_moved)
        bubble.drag_finished.connect(self._on_bubble_drag_finished)
        bubble.dropped_at.connect(self._on_bubble_dropped_at)
        bubble.move(bx, by)

        self._bubble_window = bubble
        self.hide()
        bubble.show()
        bubble.raise_()
        return True

    def restore_from_bubble(self) -> bool:
        """Restore MainWindow clamped into the bubble's current screen availableGeometry()."""
        if self._bubble_window is None:
            return False
        bubble = self._bubble_window
        screen = bubble.screen() or self.screen() or QGuiApplication.primaryScreen()
        self._bubble_window = None
        bubble.dispose()

        if self._pre_bubble_geometry is not None and screen is not None:
            avail = screen.availableGeometry()
            g = self._pre_bubble_geometry
            cx, cy, cw, ch = clamp_rect_to_available(
                g.x(),
                g.y(),
                g.width(),
                g.height(),
                avail.x(),
                avail.y(),
                avail.width(),
                avail.height(),
            )
            self.setGeometry(cx, cy, cw, ch)
        if self._pre_bubble_fullscreen:
            self.showFullScreen()
        elif self._pre_bubble_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._sync_hover_overlays()
        self._reposition_overlays()
        return True

    def toggle_bubble_mode(self) -> bool:
        if self.is_bubbled:
            return self.restore_from_bubble()
        return self.enter_bubble_mode()

    def _on_bubble_drag_started(self) -> None:
        if self.window_manager is not None:
            ws = self.active_workspace()
            self.window_manager.notify_tab_drag_started(  # type: ignore[union-attr]
                self.window_id,
                ws.kind == "ephemeral",
            )

    def _on_bubble_drag_moved(self, global_pos: object) -> None:
        if self.window_manager is not None and isinstance(global_pos, QPoint):
            self.window_manager.handle_tab_drag_move(  # type: ignore[union-attr]
                self.window_id,
                self.active_workspace().kind == "ephemeral",
                global_pos,
            )

    def _on_bubble_drag_finished(self) -> None:
        if self.window_manager is not None:
            self.window_manager.notify_tab_drag_finished()  # type: ignore[union-attr]

    def _on_bubble_dropped_at(self, global_pos: object) -> None:
        if self.window_manager is not None and isinstance(global_pos, QPoint):
            self.window_manager.try_reattach_bubble_at(  # type: ignore[union-attr]
                self.window_id,
                global_pos,
            )

    def _on_bubble_close_window_requested(self) -> None:
        self.dispose_bubble_only()
        self._force_quit = True
        self.close()

    def close_as_empty_transfer_source(self) -> None:
        """Close a window whose final tab was reattached elsewhere without deleting the tab."""
        self._closing_as_empty_source = True
        self._force_quit = True
        self.dispose_bubble_only()
        self.close()

    def has_active_hover(self) -> bool:
        """Return True when any edge hover overlay or transition timer is active."""
        return bool(
            self.top_pill.isVisible()
            or self.right_popover.isVisible()
            or (self.left_tab_rail.isVisible() and not self._external_drag_target)
            or self.autoscroll_ctrl.is_rail_visible
            or self.top_hover.needs_tick()
            or self.right_hover.needs_tick()
            or self.left_hover.needs_tick()
            or self.autoscroll_ctrl.needs_tick()
        )

    def _on_left_rail_tab_activated(self, tab_id: int) -> None:
        self._preview_timer.stop()
        self._pending_preview_tab_id = None
        self.tab_preview_card.hide()
        self.service.activate_tab(self._active_workspace_id, tab_id)
        self.left_hover.dismiss(self._clock_ms())
        self._sync_hover_overlays()
        self._sync_active_workspace_ui(show_toast=False)

    def _on_left_rail_tab_close_requested(self, tab_id: int) -> None:
        self._close_tab_by_id(tab_id)

    def _on_left_rail_tab_hovered(self, tab_id: int) -> None:
        self._pending_preview_tab_id = tab_id
        self._hovered_tile_tab_id = tab_id
        if self._preview_timer.interval() == 0:
            self.show_tab_preview(tab_id)
        else:
            self._preview_timer.start()

    def _on_left_rail_tab_unhovered(self, tab_id: int) -> None:
        if self._pending_preview_tab_id == tab_id:
            self._preview_timer.stop()
            self._pending_preview_tab_id = None

    def _on_preview_timer_fired(self) -> None:
        if self._pending_preview_tab_id is not None and self.left_tab_rail.isVisible():
            self.show_tab_preview(self._pending_preview_tab_id)

    def show_tab_preview(self, tab_id: int) -> None:
        """Display TabPreviewCard next to the hovered tile, clamped within window bounds."""
        tab = self.service.repo.get_tab(tab_id)
        if tab is None or tab.workspace_id != self._active_workspace_id:
            return
        thumb = self.thumbnail_service.get_thumbnail_bytes(tab_id)
        is_audible, is_muted = self._get_tab_audio_state(tab_id)
        self.tab_preview_card.show_for(
            tab,
            thumb,
            is_audible=is_audible,
            is_muted=is_muted,
            can_detach=can_detach_tab(len(self.window_tabs())),
        )
        self._position_tab_preview_card(tab_id)

    def _position_tab_preview_card(self, tab_id: int) -> None:
        x = self.left_tab_rail.x() + self.left_tab_rail.width() + 8
        tile_rect = self.left_tab_rail.tile_rect_in(self, tab_id)
        y = tile_rect.y() if tile_rect is not None else self.left_tab_rail.y()
        desired = QRect(x, y, self.tab_preview_card.width(), self.tab_preview_card.height())
        bounds = QRect(8, 12, max(120, self.width() - 16), max(80, self.height() - 24))
        clamped = clamp_rect_to_screen(desired, bounds)
        self.tab_preview_card.move(clamped.topLeft())
        self.tab_preview_card.raise_()

    def _on_preview_copy_url(self, url: str) -> None:
        self.handoff_service.copy_text_to_clipboard(url)
        self._show_toast("📋 Copied tab URL", "#10B981")

    # ------------------------------------------------------------------
    # Edge Hover & Overlay Geometry
    # ------------------------------------------------------------------

    def handle_pointer_sample(self, x: float, y: float, mouse_pressed: bool) -> None:
        """Forward global pointer coordinates with zero-churn early return when idle."""
        win_w = float(self.width())
        win_h = float(self.height())
        on_focus = self.stack.currentIndex() == 0

        # Zero-churn fast path: avoid Qt geometry/reposition churn during normal browsing MouseMoves.
        if not (
            self.top_pill.isVisible()
            or self.right_popover.isVisible()
            or self.left_tab_rail.isVisible()
            or self.autoscroll_ctrl.is_rail_visible
            or self.top_hover.needs_tick()
            or self.right_hover.needs_tick()
            or self.left_hover.needs_tick()
            or self.autoscroll_ctrl.needs_tick()
        ):
            autoscroll_hit = (
                on_focus
                and self.autoscroll_ctrl.enabled
                and not self._is_autoscroll_suppressed()
                and self.autoscroll_ctrl.is_in_trigger_zone(x, y, win_w, win_h)
            )
            in_any_zone = (
                self.top_hover.is_in_trigger_zone(x, y, win_w, win_h)
                or self.right_hover.is_in_trigger_zone(x, y, win_w, win_h)
                or (on_focus and self.left_hover.is_in_trigger_zone(x, y, win_w, win_h))
                or autoscroll_hit
            )
            if not in_any_zone:
                return

        now_ms = self._clock_ms()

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

        if on_focus:
            left_rects: list[RectTuple] = []
            rail_rect: RectTuple | None = None
            if self.left_tab_rail.isVisible():
                rg = self.left_tab_rail.geometry()
                rail_rect = (float(rg.x()), float(rg.y()), float(rg.width()), float(rg.height()))
                left_rects.append(rail_rect)
            if self.tab_preview_card.isVisible():
                cg = self.tab_preview_card.geometry()
                card_rect: RectTuple = (
                    float(cg.x()),
                    float(cg.y()),
                    float(cg.width()),
                    float(cg.height()),
                )
                left_rects.append(card_rect)
                if rail_rect is not None:
                    gap = bridge_rect(rail_rect, card_rect)
                    if gap is not None:
                        left_rects.append(gap)
            inside_left = point_in_overlay_union(x, y, left_rects) if left_rects else False
            self.left_hover.on_pointer(
                x,
                y,
                win_w,
                win_h,
                now_ms,
                inside_overlay=inside_left,
                mouse_pressed=mouse_pressed,
            )
        else:
            self.left_hover.reset()
            self._preview_timer.stop()
            self._pending_preview_tab_id = None
            self.tab_preview_card.hide()

        self.autoscroll_ctrl.on_pointer(
            x,
            y,
            win_w,
            win_h,
            now_ms,
            mouse_pressed=mouse_pressed,
            suppressed=self._is_autoscroll_suppressed(),
        )
        self._sync_hover_overlays()
        self._ensure_hover_timer()
        self._ensure_autoscroll_timer()

    def _on_hover_tick(self) -> None:
        now_ms = self._clock_ms()
        self.top_hover.tick(now_ms)
        self.right_hover.tick(now_ms)
        self.left_hover.tick(now_ms)
        self.autoscroll_ctrl.tick(now_ms)
        self._sync_hover_overlays()
        self._ensure_autoscroll_timer()
        if not (
            self.top_hover.needs_tick()
            or self.right_hover.needs_tick()
            or self.left_hover.needs_tick()
            or self.autoscroll_ctrl.needs_tick()
        ):
            self._hover_timer.stop()

    def _ensure_hover_timer(self) -> None:
        if (
            self.top_hover.needs_tick()
            or self.right_hover.needs_tick()
            or self.left_hover.needs_tick()
            or self.autoscroll_ctrl.needs_tick()
        ):
            if not self._hover_timer.isActive():
                self._hover_timer.start()
        elif self._hover_timer.isActive():
            self._hover_timer.stop()

    def _sync_hover_overlays(self) -> None:
        show_top = self.top_hover.is_overlay_visible
        on_focus = self.stack.currentIndex() == 0
        side_pane_open = on_focus and self.side_pane.isVisible()
        show_right = side_pane_open or self.right_hover.is_overlay_visible
        show_left = on_focus and (self._external_drag_target or self.left_hover.is_overlay_visible)
        show_bottom_rail = (
            on_focus
            and self.autoscroll_ctrl.enabled
            and not self._is_autoscroll_suppressed()
            and self.autoscroll_ctrl.is_rail_visible
        )
        changed = False

        if show_top != self.top_pill.isVisible():
            self.top_pill.setVisible(show_top)
            if show_top:
                self.top_pill.raise_()
            changed = True
        if show_right != self.right_popover.isVisible():
            self.right_popover.setVisible(show_right)
            if show_right:
                self.right_popover.raise_()
            changed = True
        if show_left != self.left_tab_rail.isVisible():
            if show_left:
                self.refresh_left_tab_rail()
                self.left_tab_rail.show()
                self.left_tab_rail.raise_()
            else:
                self.left_tab_rail.hide()
                self.tab_preview_card.hide()
                self._preview_timer.stop()
                self._pending_preview_tab_id = None
            changed = True

        if show_bottom_rail != self.autoscroll_rail.isVisible():
            self.autoscroll_rail.setVisible(show_bottom_rail)
            if show_bottom_rail:
                self.autoscroll_rail.raise_()
            changed = True
        if show_bottom_rail:
            self.autoscroll_rail.update_visual(
                self.autoscroll_ctrl.proximity,
                self.autoscroll_ctrl.speed_px_per_sec,
                cooling_down=(self.autoscroll_ctrl.state == AutoScrollState.COOLING_DOWN),
            )

        want_top_nub = not show_top
        want_right_nub = not show_right
        want_left_nub = on_focus and not show_left
        want_bottom_nub = (
            on_focus
            and self.autoscroll_ctrl.enabled
            and not self._is_autoscroll_suppressed()
            and not show_bottom_rail
        )
        if self.top_nub.isVisible() != want_top_nub:
            self.top_nub.setVisible(want_top_nub)
            changed = True
        if self.right_nub.isVisible() != want_right_nub:
            self.right_nub.setVisible(want_right_nub)
            changed = True
        if self.left_nub.isVisible() != want_left_nub:
            self.left_nub.setVisible(want_left_nub)
            changed = True
        if self.bottom_nub.isVisible() != want_bottom_nub:
            self.bottom_nub.setVisible(want_bottom_nub)
            changed = True

        if changed:
            self._sync_side_pane_layout_margins()
            self._reposition_overlays()

    def _reposition_overlays(self) -> None:
        w = self.width()
        h = self.height()

        # Permanent top drag strip (raised above QStackedWidget, below TopGlassPill & overlays)
        self._sync_top_chrome_margins()
        if not self.isFullScreen():
            drag_h = 14 if self.stack.currentIndex() == 0 else 48
            self.top_drag_bar.setGeometry(2, 2, max(0, w - 4), drag_h)
            self.top_drag_bar.raise_()

        # Edge nubs (positioned cleanly inside each 6px hover trigger zone)
        self.top_nub.move((w - self.top_nub.width()) // 2, 2)
        self.top_nub.raise_()
        self.right_nub.move(w - self.right_nub.width() - 2, (h - self.right_nub.height()) // 2)
        self.right_nub.raise_()
        self.left_nub.move(2, (h - self.left_nub.height()) // 2)
        if self.left_nub.isVisible():
            self.left_nub.raise_()
        self.bottom_nub.move((w - self.bottom_nub.width()) // 2, h - self.bottom_nub.height() - 2)
        if self.bottom_nub.isVisible():
            self.bottom_nub.raise_()

        # Bottom Auto-Scroll Hover Rail (middle-down)
        rx, ry, rw, rh = self.autoscroll_ctrl.rail_rect(float(w), float(h))
        if rw > 0 and rh > 0:
            self.autoscroll_rail.setFixedSize(int(round(rw)), int(round(rh)))
            self.autoscroll_rail.move(int(round(rx)), int(round(ry)))
            if self.autoscroll_rail.isVisible():
                self.autoscroll_rail.raise_()

        # Downloads Drawer (top-right / centered overlay)
        dl_x = max(16, (w - self.downloads_drawer.width()) // 2)
        dl_y = max(56, int((h - self.downloads_drawer.height()) * 0.30))
        self.downloads_drawer.move(dl_x, dl_y)
        if self.downloads_drawer.isVisible():
            self.downloads_drawer.raise_()

        # Left Tab Rail (middle-left)
        tile_count = max(1, len(self.left_tab_rail.tile_ids))
        max_rail_h = max(120, h - 104)
        rail_h = min(max_rail_h, max(120, tile_count * 46 + 96))
        self.left_tab_rail.setFixedHeight(rail_h)
        self.left_tab_rail.move(10, max(52, (h - rail_h) // 2))
        if self.left_tab_rail.isVisible():
            self.left_tab_rail.raise_()
        if self.tab_preview_card.isVisible() and self.tab_preview_card.current_tab_id is not None:
            self._position_tab_preview_card(self.tab_preview_card.current_tab_id)

        # Top Glass Pill (centered, clamped inside window)
        self.top_pill.adjustSize()
        pill_x = max(10, (w - self.top_pill.width()) // 2)
        self.top_pill.move(pill_x, 10)
        if self.top_pill.isVisible():
            self.top_pill.raise_()

        # Right Sidebar Rail (middle-right outer edge)
        self.right_popover.adjustSize()
        pop_x = max(10, w - self.right_popover.width() - 10)
        pop_y = max(16, (h - self.right_popover.height()) // 2)
        self.right_popover.move(pop_x, pop_y)

        # Centered Spotlight URL bar
        self.spotlight.adjustSize()
        spot_x = max(16, (w - self.spotlight.width()) // 2)
        spot_y = max(48, int(h * 0.22))
        self.spotlight.move(spot_x, spot_y)
        if self.spotlight.isVisible():
            self.spotlight.raise_()

        # Floating SidePane (direct child overlay when undocked; leaves room for the rail)
        if self.side_pane.is_floating and self.side_pane.parent() is self:
            rail_reserve = self._right_rail_reserve_px()
            avail_w = max(240, w - rail_reserve - 16)
            pane_w = min(400, max(340, int(w * 0.32)), avail_w)
            pane_h = max(240, h - 72)
            pane_x = max(12, w - rail_reserve - pane_w)
            self.side_pane.setGeometry(QRect(pane_x, 54, pane_w, pane_h))
            if self.side_pane.isVisible():
                self.side_pane.raise_()

        if self.right_popover.isVisible():
            self.right_popover.raise_()

        # Web Memory Drawer (centered overlay)
        drawer_x = max(16, (w - self.web_memory_drawer.width()) // 2)
        drawer_y = max(52, int((h - self.web_memory_drawer.height()) * 0.35))
        self.web_memory_drawer.move(drawer_x, drawer_y)
        if self.web_memory_drawer.isVisible():
            self.web_memory_drawer.raise_()

        # AI Preview Popover (cursor-anchored in Selection Mode, right-aligned otherwise)
        if self.ai_popover.anchor_global_pos is not None:
            anc_x, anc_y = self.ai_popover.anchor_global_pos
            local_anc = self.mapFromGlobal(QPoint(anc_x, anc_y))
            desired = QRect(
                local_anc.x() + 12,
                local_anc.y() + 12,
                self.ai_popover.width(),
                self.ai_popover.height(),
            )
            bounds = QRect(12, 20, max(120, w - 24), max(80, h - 32))
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                avail_local = QRect(
                    self.mapFromGlobal(avail.topLeft()),
                    self.mapFromGlobal(avail.bottomRight()),
                )
                clipped = bounds.intersected(avail_local)
                if clipped.isValid():
                    bounds = clipped
            clamped = clamp_rect_to_screen(desired, bounds)
            self.ai_popover.move(clamped.topLeft())
        else:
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

        # Permission Prompt Banner (top-center below pill rim)
        self.permission_banner.adjustSize()
        pb_x = max(16, (w - self.permission_banner.width()) // 2)
        pb_y = 64 if self.top_pill.isVisible() else 18
        self.permission_banner.move(pb_x, pb_y)
        if self.permission_banner.isVisible():
            self.permission_banner.raise_()

        # Find-in-page Bar (top-right floating overlay)
        self.find_bar.adjustSize()
        fb_x = max(16, w - self.find_bar.width() - 20)
        fb_y = 62 if self.top_pill.isVisible() else 16
        self.find_bar.move(fb_x, fb_y)
        if self.find_bar.isVisible():
            self.find_bar.raise_()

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

    def set_window_opacity_percent(self, percent: int, *, persist: bool = True) -> int:
        """Apply window opacity (50%–100%) using DWM LWA_ALPHA and optionally persist."""
        clamped = max(50, min(100, int(percent)))
        self.setWindowOpacity(clamped / 100.0)
        self.top_pill.set_opacity_percent(clamped)
        if persist:
            self.settings_service.set_window_opacity_percent(clamped)
        return clamped

    def _on_top_pill_opacity_drag_finished(self) -> None:
        self.top_hover.unlock_focus(self._clock_ms(), start_exit_grace=True)
        self._ensure_hover_timer()

    def showEvent(self, event) -> None:  # noqa: ANN001, N802
        super().showEvent(event)
        enable_win32_snap_styles(self)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if not self.isFullScreen():
                enable_win32_snap_styles(self)
            self._sync_top_chrome_margins()
            self._reposition_overlays()

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        self._reposition_overlays()

    def nativeEvent(self, event_type, message):  # noqa: ANN001, ANN201
        if self._hotkey_registered and is_hotkey_native_event(event_type, message):
            self.toggle_window_visibility()
            return True, 0
        nc_handled, nc_result = process_nccalcsize_event(self, event_type, message)
        if nc_handled:
            return True, nc_result
        fg = self.frameGeometry()
        top_band_w = fg.width() * self.top_hover.config.band_ratio
        top_band_left = int(fg.left() + (fg.width() - top_band_w) / 2.0)
        top_band_right = int(top_band_left + top_band_w)
        top_band_exempt = (top_band_left, top_band_right)

        right_band_h = fg.height() * self.right_hover.config.band_ratio
        right_band_top = int(fg.top() + (fg.height() - right_band_h) / 2.0)
        right_band_bottom = int(right_band_top + right_band_h)
        right_band_exempt = (right_band_top, right_band_bottom)

        left_band_exempt: tuple[int, int] | None = None
        bottom_band_exempt: tuple[int, int] | None = None
        if self.stack.currentIndex() == 0:
            band_h = fg.height() * 0.25
            band_top = int(fg.top() + (fg.height() - band_h) / 2.0)
            band_bottom = int(band_top + band_h)
            left_band_exempt = (band_top, band_bottom)
            if self.autoscroll_ctrl.enabled:
                band_w = fg.width() * self.autoscroll_ctrl.config.band_ratio
                band_left = int(fg.left() + (fg.width() - band_w) / 2.0)
                band_right = int(band_left + band_w)
                bottom_band_exempt = (band_left, band_right)
        handled, result = process_native_event(
            self,
            event_type,
            message,
            rim_px=6,
            corner_px=12,
            left_band_exempt=left_band_exempt,
            right_band_exempt=right_band_exempt,
            top_band_exempt=top_band_exempt,
            bottom_band_exempt=bottom_band_exempt,
        )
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
        self._autoscroll_timer.stop()
        self._preview_timer.stop()
        self._memory_embed_timer.stop()
        self.permission_banner.dismiss_all()
        for timer in list(self._capture_timers.values()):
            timer.stop()
            timer.deleteLater()
        self._capture_timers.clear()

        # Strict disposal order: (1) bubble, ghost & preview card, (2) DevTools, (3) Popups, (4) viewports
        self._dispose_drag_ghost()
        self.dispose_bubble_only()
        self.tab_preview_card.hide()

        if self.embedding_worker is not None:
            self.embedding_worker.stop(5000)
        if self.ollama_workers is not None:
            self.ollama_workers.shutdown(5000)

        if self._devtools_window is not None:
            self._devtools_window.detach()
            self._devtools_window.close()
            self._devtools_window = None
        for popup in list(self._popup_dialogs):
            popup.dispose()
            popup.close()
        self._popup_dialogs.clear()

        owned_ids_to_close: list[int] = []
        if (
            self.window_manager is not None
            and self.window_id != self.window_manager.primary_window_id  # type: ignore[union-attr]
            and not self.window_manager.is_quitting_all  # type: ignore[union-attr]
            and not self._closing_as_empty_source
        ):
            owned_ids_to_close = [t.id for t in self.window_tabs()]

        for tab_id in list(self._tab_viewports.keys()):
            self._dispose_tab_viewport(tab_id)
        self.side_pane.dispose_viewport()

        for tid in owned_ids_to_close:
            self.thumbnail_service.discard_tab(tid)
            self.service.close_tab(tid)
            if self.window_manager is not None:
                self.window_manager.release_tab_claim(tid)  # type: ignore[union-attr]

        if self.window_manager is not None:
            self.window_manager.on_window_closed(self.window_id)  # type: ignore[union-attr]
        else:
            if self.ipc_server is not None:
                self.ipc_server.close()
            if self.profile_manager is not None:
                self.profile_manager.shutdown()
        super().closeEvent(event)
