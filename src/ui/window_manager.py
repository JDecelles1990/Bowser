"""Single-process multi-window coordinator for detached tabs and floating favicon bubbles."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QPoint, QRect, QTimer
from PySide6.QtGui import QGuiApplication

from src.core.detach_bubble import (
    DetachedTabTransferPayload,
    can_detach_tab,
    can_enter_bubble_mode,
    can_reattach_to_workspace,
    clamp_rect_to_available,
    compute_drop_insert_index,
    should_tear_off_tab,
)
from src.core.models import Tab
from src.core.shortcuts import ShortcutRegistry
from src.core.viewport import ViewportFactory, ViewportProtocol
from src.services.browser_service import BrowserService
from src.services.capture_service import CaptureService
from src.services.downloads_service import DownloadsService
from src.services.handoff_service import HandoffService
from src.services.ipc_bridge import BowserSingleInstance
from src.services.ollama_client import OllamaClient
from src.services.permissions_service import PermissionsService
from src.services.profile_manager import ProfileManager
from src.services.settings_service import SettingsService
from src.services.shield_service import ShieldService
from src.services.thumbnail_service import ThumbnailService
from src.services.tts_bridge_service import TtsBridgeService
from src.services.web_memory_service import WebMemoryService


class WindowManager(QObject):
    """Owns all top-level MainWindow instances and guarantees single final ProfileManager shutdown."""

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
        thumbnail_service: ThumbnailService | None = None,
        settings_service: SettingsService | None = None,
        permissions_service: PermissionsService | None = None,
        downloads_service: DownloadsService | None = None,
        tts_bridge_service: TtsBridgeService | None = None,
        ipc_server: BowserSingleInstance | None = None,
        interceptor: Any | None = None,
        capture_debounce_ms: int = 1500,
        tab_preview_delay_ms: int = 100,
        clock_ms: Callable[[], float] | None = None,
        external_url_launcher: Callable[[str], bool] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.shortcut_registry = shortcut_registry
        self.viewport_factory = viewport_factory
        self.profile_manager = profile_manager
        self.shield_service = shield_service
        self.web_memory_service = web_memory_service
        self.ollama_client = ollama_client
        self.data_dir = (data_dir or service.repo.db.db_path.parent).resolve()
        self.capture_service = capture_service
        self.handoff_service = handoff_service
        self.thumbnail_service = thumbnail_service
        self.settings_service = settings_service
        self.permissions_service = permissions_service
        self.downloads_service = downloads_service
        self.tts_bridge_service = tts_bridge_service
        self.ipc_server = ipc_server
        self.interceptor = interceptor
        self.capture_debounce_ms = capture_debounce_ms
        self.tab_preview_delay_ms = tab_preview_delay_ms
        self.clock_ms = clock_ms
        self.external_url_launcher = external_url_launcher

        self._windows: dict[str, Any] = {}
        self._primary_id: str = "main"
        self._tab_owners: dict[int, str] = {}
        self._shutdown_called: bool = False
        self._quitting_all: bool = False
        self._active_drag_source_id: str | None = None

    @property
    def primary_window_id(self) -> str:
        return self._primary_id

    @property
    def is_quitting_all(self) -> bool:
        return self._quitting_all

    def windows(self) -> list[Any]:
        """Return all live registered MainWindow instances."""
        return list(self._windows.values())

    def get_window(self, window_id: str) -> Any | None:
        return self._windows.get(window_id)

    def primary_window(self) -> Any | None:
        return self._windows.get(self._primary_id) or (
            next(iter(self._windows.values()), None)
        )

    def register_window(self, win: Any, *, primary: bool = False) -> None:
        """Register an existing MainWindow instance with this coordinator."""
        wid = str(win.window_id)
        self._windows[wid] = win
        if primary or wid == "main":
            self._primary_id = wid
        win.window_manager = self
        # Inherit shared service references when created via WindowManager
        if self.thumbnail_service is None and hasattr(win, "thumbnail_service"):
            self.thumbnail_service = win.thumbnail_service
        if self.settings_service is None and hasattr(win, "settings_service"):
            self.settings_service = win.settings_service
        if self.permissions_service is None and hasattr(win, "permissions_service"):
            self.permissions_service = win.permissions_service
        if self.downloads_service is None and hasattr(win, "downloads_service"):
            self.downloads_service = win.downloads_service
        if self.tts_bridge_service is None and hasattr(win, "tts_bridge_service"):
            self.tts_bridge_service = win.tts_bridge_service
        if self.shield_service is None and hasattr(win, "shield_service"):
            self.shield_service = win.shield_service
        if self.web_memory_service is None and hasattr(win, "web_memory_service"):
            self.web_memory_service = win.web_memory_service
        if self.capture_service is None and hasattr(win, "capture_service"):
            self.capture_service = win.capture_service
        if self.handoff_service is None and hasattr(win, "handoff_service"):
            self.handoff_service = win.handoff_service

    def claim_tab(self, window_id: str, tab_id: int) -> None:
        """Assign ownership of `tab_id` to `window_id`."""
        if window_id == self._primary_id:
            self._tab_owners.pop(tab_id, None)
        else:
            self._tab_owners[tab_id] = window_id

    def release_tab_claim(self, tab_id: int) -> None:
        self._tab_owners.pop(tab_id, None)

    def owned_tabs_for_window(self, window_id: str, workspace_id: int) -> list[Tab]:
        """Return ordered tabs in `workspace_id` belonging to `window_id`."""
        all_tabs = self.service.list_tabs(workspace_id)
        if window_id == self._primary_id:
            return [
                tab
                for tab in all_tabs
                if self._tab_owners.get(tab.id, self._primary_id) == window_id
            ]
        return [tab for tab in all_tabs if self._tab_owners.get(tab.id) == window_id]

    def _spawn_secondary_window(
        self,
        *,
        window_id: str,
        workspace_id: int,
        transferred: tuple[Tab, ViewportProtocol | None],
        source_geometry: QRect,
    ) -> Any:
        from src.ui.main_window import MainWindow

        kwargs: dict[str, Any] = {
            "service": self.service,
            "shortcut_registry": self.shortcut_registry,
            "viewport_factory": self.viewport_factory,
            "profile_manager": self.profile_manager,
            "shield_service": self.shield_service,
            "web_memory_service": self.web_memory_service,
            "ollama_client": self.ollama_client,
            "data_dir": self.data_dir,
            "capture_service": self.capture_service,
            "handoff_service": self.handoff_service,
            "thumbnail_service": self.thumbnail_service,
            "settings_service": self.settings_service,
            "permissions_service": self.permissions_service,
            "downloads_service": self.downloads_service,
            "tts_bridge_service": self.tts_bridge_service,
            "ipc_server": None,
            "auto_probe_ollama": False,
            "capture_debounce_ms": self.capture_debounce_ms,
            "tab_preview_delay_ms": self.tab_preview_delay_ms,
            "enable_tray_icon": False,
            "enable_global_hotkey": False,
            "startup_enabled": False,
            "external_url_launcher": self.external_url_launcher,
            "window_id": window_id,
            "window_manager": self,
            "initial_workspace_id": workspace_id,
            "initial_transferred": transferred,
        }
        if self.clock_ms is not None:
            kwargs["clock_ms"] = self.clock_ms

        win = MainWindow(**kwargs)
        screen = QGuiApplication.screenAt(source_geometry.center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            cx, cy, cw, ch = clamp_rect_to_available(
                source_geometry.x() + 36,
                source_geometry.y() + 36,
                source_geometry.width(),
                source_geometry.height(),
                avail.x(),
                avail.y(),
                avail.width(),
                avail.height(),
            )
            win.setGeometry(cx, cy, cw, ch)
        else:
            win.move(source_geometry.x() + 36, source_geometry.y() + 36)
        self.register_window(win, primary=False)
        return win

    def detach_tab(self, source_window_id: str, tab_id: int) -> Any | None:
        """Detach `tab_id` from `source_window_id` into a new top-level MainWindow without reloading."""
        source = self._windows.get(source_window_id)
        if source is None:
            return None
        source_tabs = source.window_tabs()
        if not can_detach_tab(len(source_tabs)):
            source._show_toast("Single-tab window — use Bubble Mode (Alt+B)", "#F59E0B")
            return None
        if not any(t.id == tab_id for t in source_tabs):
            return None

        source_geom = source.geometry()
        source._capture_tab_thumbnail(tab_id)
        source.hide_tab_preview_immediately()

        tab, viewport = source.extract_tab_for_transfer(tab_id)
        if tab is None:
            return None

        new_win_id = f"win_{uuid.uuid4().hex[:8]}"
        self._tab_owners[tab.id] = new_win_id

        detached = self._spawn_secondary_window(
            window_id=new_win_id,
            workspace_id=tab.workspace_id,
            transferred=(tab, viewport),
            source_geometry=source_geom,
        )
        detached.show()
        detached.raise_()
        detached.activateWindow()
        if viewport is not None:
            QTimer.singleShot(0, viewport.widget().show)

        # Activate nearest remaining neighbor tab in source window
        remaining = source.window_tabs()
        if remaining:
            self.service.activate_tab(source.active_workspace_id, remaining[0].id)
        source._sync_active_workspace_ui(show_toast=False)
        return detached

    def detach_tab_to_bubble(
        self,
        source_window_id: str,
        tab_id: int,
        drop_global_pos: QPoint | None = None,
    ) -> Any | None:
        """Detach `tab_id` straight into a FloatingFaviconBubble at `drop_global_pos`."""
        from src.ui.bubble_window import BUBBLE_SIZE

        source = self._windows.get(source_window_id)
        if source is None:
            return None
        source_tabs = source.window_tabs()
        if not can_detach_tab(len(source_tabs)):
            return None
        if not any(t.id == tab_id for t in source_tabs):
            return None

        source_geom = source.geometry()
        source._capture_tab_thumbnail(tab_id)
        source.hide_tab_preview_immediately()

        tab, viewport = source.extract_tab_for_transfer(tab_id)
        if tab is None:
            return None

        new_win_id = f"win_{uuid.uuid4().hex[:8]}"
        self._tab_owners[tab.id] = new_win_id

        detached = self._spawn_secondary_window(
            window_id=new_win_id,
            workspace_id=tab.workspace_id,
            transferred=(tab, viewport),
            source_geometry=source_geom,
        )
        preferred_origin: tuple[int, int] | None = None
        if drop_global_pos is not None:
            preferred_origin = (
                drop_global_pos.x() - BUBBLE_SIZE // 2,
                drop_global_pos.y() - BUBBLE_SIZE // 2,
            )
        detached.enter_bubble_mode(preferred_origin=preferred_origin)

        remaining = source.window_tabs()
        if remaining:
            self.service.activate_tab(source.active_workspace_id, remaining[0].id)
        source._sync_active_workspace_ui(show_toast=False)
        return detached

    def reattach_tab(
        self,
        payload: DetachedTabTransferPayload,
        target_window_id: str,
        insert_index: int | None = None,
    ) -> bool:
        """Move a tab & its live viewport from source window onto target window's LeftTabRail."""
        if payload.source_window_id == target_window_id:
            return False
        source = self._windows.get(payload.source_window_id)
        target = self._windows.get(target_window_id)
        if source is None or target is None:
            return False

        target_ws = target.active_workspace()
        if not can_reattach_to_workspace(payload.is_ephemeral, target_ws.kind == "ephemeral"):
            target._show_toast(
                "Cannot mix ephemeral and persistent workspace tabs.",
                "#F59E0B",
            )
            return False

        if source.is_bubbled:
            source.dispose_bubble_only()

        tab, viewport = source.extract_tab_for_transfer(payload.tab_id)
        if tab is None:
            return False

        moved = self.service.move_tab_to_workspace_at(
            tab.id,
            target_ws.id,
            insert_index,
            activate=True,
        )
        if moved is None:
            return False

        self.claim_tab(target_window_id, moved.id)
        target.accept_transferred_tab(
            moved,
            viewport,
            preserve_muted=payload.is_muted,
        )
        if viewport is not None:
            QTimer.singleShot(0, viewport.widget().show)

        remaining_in_source = source.window_tabs()
        if not remaining_in_source:
            source.close_as_empty_transfer_source()
        else:
            self.service.activate_tab(source.active_workspace_id, remaining_in_source[0].id)
            source._sync_active_workspace_ui(show_toast=False)
        return True

    def notify_tab_drag_started(self, source_window_id: str, is_ephemeral: bool) -> None:
        """Auto-reveal compatible sibling windows' LeftTabRail with neon drop-target highlight."""
        self._active_drag_source_id = source_window_id
        for wid, win in list(self._windows.items()):
            if wid == source_window_id:
                continue
            if not win.isVisible() or win.is_bubbled:
                continue
            target_eph = win.active_workspace().kind == "ephemeral"
            if can_reattach_to_workspace(is_ephemeral, target_eph):
                win.set_external_drag_target(True)

    def notify_tab_drag_finished(self) -> None:
        """Collapse auto-revealed drag-target rails back to Focus Canvas state."""
        self._active_drag_source_id = None
        for win in list(self._windows.values()):
            win.left_tab_rail.update_external_drop_preview(None)
            win.set_external_drag_target(False)

    def handle_tab_drag_move(
        self,
        source_window_id: str,
        is_ephemeral: bool,
        global_pos: QPoint,
    ) -> None:
        """Update live 2px drop-indicator lines across source and compatible sibling rails."""
        for wid, win in list(self._windows.items()):
            if not win.isVisible() or win.is_bubbled:
                continue
            if wid == source_window_id:
                win.left_tab_rail.update_external_drop_preview(global_pos)
            elif can_reattach_to_workspace(
                is_ephemeral,
                win.active_workspace().kind == "ephemeral",
            ):
                win.left_tab_rail.update_external_drop_preview(global_pos)
            else:
                win.left_tab_rail.update_external_drop_preview(None)

    def handle_tab_drag_drop(
        self,
        source_window_id: str,
        tab_id: int,
        global_pos: QPoint,
    ) -> str:
        """Finalize a mouse-grab tab drag: reattach, reorder locally, tear off to bubble, or cancel."""
        from src.ui.bubble_window import BUBBLE_SIZE

        source = self._windows.get(source_window_id)
        if source is None:
            return "cancelled"
        payload = source.build_tab_transfer_payload(tab_id)
        if payload is None:
            return "cancelled"

        # 1) Check compatible / incompatible sibling LeftTabRail drop targets
        for wid, target in list(self._windows.items()):
            if wid == source_window_id or not target.isVisible() or target.is_bubbled:
                continue
            if not target.left_tab_rail_global_rect().contains(global_pos):
                continue
            if not can_reattach_to_workspace(
                payload.is_ephemeral,
                target.active_workspace().kind == "ephemeral",
            ):
                target._show_toast(
                    "Cannot mix ephemeral and persistent workspace tabs.",
                    "#F59E0B",
                )
                return "rejected"
            insert_idx = compute_drop_insert_index(
                global_pos.y(),
                target.left_tab_rail.tile_centers_y_in_global(),
            )
            ok = self.reattach_tab(payload, wid, insert_idx)
            return "reattached" if ok else "cancelled"

        # 2) Check local reorder on source LeftTabRail
        src_rail_qrect = source.left_tab_rail_global_rect()
        if src_rail_qrect.contains(global_pos):
            insert_idx = compute_drop_insert_index(
                global_pos.y(),
                source.left_tab_rail.tile_centers_y_in_global(),
            )
            self.service.move_tab_to_workspace_at(
                tab_id,
                source.active_workspace_id,
                insert_idx,
                activate=True,
            )
            source._sync_active_workspace_ui(show_toast=False)
            return "reordered"

        # 3) Check tear-off outside window OR clearly past the LeftTabRail (works maximized!)
        fg = source.frameGeometry()
        tear_off = should_tear_off_tab(
            (global_pos.x(), global_pos.y()),
            (fg.x(), fg.y(), fg.width(), fg.height()),
            (src_rail_qrect.x(), src_rail_qrect.y(), src_rail_qrect.width(), src_rail_qrect.height()),
        )
        if tear_off:
            wtabs = source.window_tabs()
            if can_detach_tab(len(wtabs)):
                self.detach_tab_to_bubble(source_window_id, tab_id, global_pos)
                return "bubbled"
            if can_enter_bubble_mode(len(wtabs)):
                source.enter_bubble_mode(
                    preferred_origin=(
                        global_pos.x() - BUBBLE_SIZE // 2,
                        global_pos.y() - BUBBLE_SIZE // 2,
                    )
                )
                return "bubbled"

        return "cancelled"

    def try_reattach_bubble_at(self, source_window_id: str, global_pos: QPoint) -> bool:
        """If a dragged bubble is released over a compatible sibling LeftTabRail, reattach it."""
        source = self._windows.get(source_window_id)
        if source is None:
            return False
        payload = source.build_tab_transfer_payload()
        if payload is None:
            return False

        for wid, target in list(self._windows.items()):
            if wid == source_window_id or not target.isVisible() or target.is_bubbled:
                continue
            rail_rect = target.left_tab_rail_global_rect()
            if not rail_rect.contains(global_pos):
                continue
            target_eph = target.active_workspace().kind == "ephemeral"
            if not can_reattach_to_workspace(payload.is_ephemeral, target_eph):
                target._show_toast(
                    "Cannot mix ephemeral and persistent workspace tabs.",
                    "#F59E0B",
                )
                return False
            insert_idx = compute_drop_insert_index(
                global_pos.y(),
                target.left_tab_rail.tile_centers_y_in_global(),
            )
            return self.reattach_tab(payload, wid, insert_idx)
        return False

    def existing_bubble_origins(self, exclude_window_id: str) -> list[tuple[int, int]]:
        """Return screen origins of all currently visible bubbles except `exclude_window_id`."""
        origins: list[tuple[int, int]] = []
        for wid, win in self._windows.items():
            if wid == exclude_window_id:
                continue
            bubble = getattr(win, "bubble_window", None)
            if bubble is not None and bubble.isVisible():
                origins.append((bubble.x(), bubble.y()))
        return origins

    def on_window_closed(self, window_id: str) -> None:
        """Remove a closed window and shut down ProfileManager ONLY after the very last window."""
        self._windows.pop(window_id, None)
        stale_tabs = [tid for tid, owner in self._tab_owners.items() if owner == window_id]
        for tid in stale_tabs:
            self._tab_owners.pop(tid, None)

        if window_id == self._primary_id and self._windows:
            next_primary = next(iter(self._windows.keys()))
            self._primary_id = next_primary
            # Reassign unclaimed tabs cleanly so the new primary stays authoritative
            for tid, owner in list(self._tab_owners.items()):
                if owner == next_primary:
                    self._tab_owners.pop(tid, None)

        if not self._windows:
            if self.ipc_server is not None:
                self.ipc_server.close()
            if self.profile_manager is not None and not self._shutdown_called:
                self._shutdown_called = True
                self.profile_manager.shutdown()

    def quit_all(self) -> None:
        """Gracefully close all windows (secondary first, primary last) preserving DB tabs."""
        self._quitting_all = True
        secondary_ids = [wid for wid in list(self._windows.keys()) if wid != self._primary_id]
        for wid in secondary_ids:
            win = self._windows.get(wid)
            if win is not None:
                win._force_quit = True
                win.close()
        primary = self._windows.get(self._primary_id)
        if primary is not None:
            primary._force_quit = True
            primary.close()
