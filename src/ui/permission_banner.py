"""Direct-child floating Dark Neon Glass site permission prompt banner."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from src.core.permissions import (
    PERMISSION_EMOJIS,
    PERMISSION_LABELS,
    PermissionType,
)


@dataclass(slots=True)
class _PendingPermission:
    origin: str
    permission_type: PermissionType
    is_ephemeral: bool
    respond: Callable[[bool], None]


class PermissionPromptBanner(QFrame):
    """Floating non-reflowing prompt for microphone, camera, notifications, location, and clipboard."""

    decision_made = Signal(str, str, bool, bool, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PermissionBanner")
        self.setMinimumWidth(460)
        self.setMaximumWidth(640)
        self._queue: deque[_PendingPermission] = deque()
        self._current: _PendingPermission | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        msg_row = QHBoxLayout()
        msg_row.setSpacing(8)
        self.icon_label = QLabel("🎙️", self)
        self.icon_label.setProperty("class", "SectionTitle")
        self.message_label = QLabel("", self)
        self.message_label.setProperty("class", "SectionTitle")
        self.message_label.setWordWrap(True)
        msg_row.addWidget(self.icon_label)
        msg_row.addWidget(self.message_label, stretch=1)
        root.addLayout(msg_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.allow_always_btn = QPushButton("Allow Always", self)
        self.allow_always_btn.setProperty("class", "ActionPillBtn")
        self.allow_always_btn.setObjectName("PermAllowAlwaysBtn")

        self.allow_once_btn = QPushButton("Allow Once", self)
        self.allow_once_btn.setProperty("class", "FavoriteChip")
        self.allow_once_btn.setObjectName("PermAllowOnceBtn")

        self.deny_always_btn = QPushButton("Deny Always", self)
        self.deny_always_btn.setProperty("class", "FavoriteChip")
        self.deny_always_btn.setObjectName("PermDenyAlwaysBtn")

        self.deny_once_btn = QPushButton("Deny Once", self)
        self.deny_once_btn.setProperty("class", "FavoriteChip")
        self.deny_once_btn.setObjectName("PermDenyOnceBtn")

        for btn in (
            self.allow_always_btn,
            self.allow_once_btn,
            self.deny_always_btn,
            self.deny_once_btn,
        ):
            btn_row.addWidget(btn)
        root.addLayout(btn_row)

        self.allow_always_btn.clicked.connect(lambda: self._resolve_current(True, True))
        self.allow_once_btn.clicked.connect(lambda: self._resolve_current(True, False))
        self.deny_always_btn.clicked.connect(lambda: self._resolve_current(False, True))
        self.deny_once_btn.clicked.connect(lambda: self._resolve_current(False, False))

    @property
    def current_request(self) -> _PendingPermission | None:
        return self._current

    def enqueue_request(
        self,
        origin: str,
        permission_type: PermissionType,
        *,
        is_ephemeral: bool,
        respond: Callable[[bool], None],
    ) -> None:
        """Queue a permission request and display it immediately if idle."""
        req = _PendingPermission(
            origin=origin,
            permission_type=permission_type,
            is_ephemeral=is_ephemeral,
            respond=respond,
        )
        if self._current is None:
            self._show_request(req)
        else:
            self._queue.append(req)

    def _show_request(self, req: _PendingPermission) -> None:
        self._current = req
        emoji = PERMISSION_EMOJIS.get(req.permission_type, "🔐")
        label = PERMISSION_LABELS.get(req.permission_type, req.permission_type)
        suffix = " (ephemeral session)" if req.is_ephemeral else ""
        self.icon_label.setText(emoji)
        self.message_label.setText(f"{req.origin} wants to use {label}{suffix}")
        self.allow_always_btn.setText("Allow (Session)" if req.is_ephemeral else "Allow Always")
        self.deny_always_btn.setText("Deny (Session)" if req.is_ephemeral else "Deny Always")
        self.adjustSize()
        self.show()
        self.raise_()

    def _resolve_current(self, allowed: bool, persist: bool) -> None:
        req = self._current
        if req is None:
            self.hide()
            return
        self._current = None
        self.decision_made.emit(
            req.origin,
            req.permission_type,
            allowed,
            persist,
            req.is_ephemeral,
        )
        try:
            req.respond(allowed)
        except Exception:
            pass

        if self._queue:
            self._show_request(self._queue.popleft())
        else:
            self.hide()

    def dismiss_as_deny_once(self) -> None:
        """Deny the active prompt once (used on Esc)."""
        if self._current is not None:
            self._resolve_current(False, False)

    def dismiss_all(self) -> None:
        """Deny all queued prompts once during shutdown so no permission object leaks."""
        while self._current is not None:
            self._resolve_current(False, False)
        while self._queue:
            req = self._queue.popleft()
            try:
                req.respond(False)
            except Exception:
                pass
        self.hide()
