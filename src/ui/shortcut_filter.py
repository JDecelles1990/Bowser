"""Single QApplication-level shortcut and pointer-tracking event filter."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QCursor, QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from src.core.shortcuts import KeyChord, ShortcutRegistry

_SPECIAL_QT_KEYS: dict[int, str] = {
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Backtab): "Tab",
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Escape): "Escape",
    int(Qt.Key.Key_Return): "Return",
    int(Qt.Key.Key_Enter): "Return",
    int(Qt.Key.Key_F8): "F8",
    int(Qt.Key.Key_F9): "F9",
}


def is_altgr_key_event(
    *,
    has_group_switch: bool,
    has_ctrl: bool,
    has_alt: bool,
    text: str,
) -> bool:
    """Detect Windows/X11 AltGr keystrokes so special characters never trigger browser chords."""
    if has_group_switch:
        return True
    # On Windows EN/FR/EU layouts, AltGr arrives as Ctrl+Alt together with printable text.
    if has_ctrl and has_alt and text and len(text) == 1:
        ch = text[0]
        if ord(ch) >= 32 and ch.isprintable():
            return True
    return False


def qt_key_to_chord(
    modifiers: Qt.KeyboardModifier,
    key: int,
    text: str = "",
) -> KeyChord | None:
    """Convert a Qt key + modifiers into a canonical KeyChord (or None if ignored/AltGr)."""
    has_ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
    has_alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
    has_shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
    has_group_switch = bool(modifiers & Qt.KeyboardModifier.GroupSwitchModifier)

    if is_altgr_key_event(
        has_group_switch=has_group_switch,
        has_ctrl=has_ctrl,
        has_alt=has_alt,
        text=text,
    ):
        return None

    key_name: str | None = _SPECIAL_QT_KEYS.get(int(key))
    if int(key) == int(Qt.Key.Key_Backtab):
        has_shift = True

    if key_name is None:
        if int(Qt.Key.Key_0) <= int(key) <= int(Qt.Key.Key_9):
            key_name = chr(int(key))
        elif int(Qt.Key.Key_A) <= int(key) <= int(Qt.Key.Key_Z):
            key_name = chr(int(key))
        else:
            return None

    mods: list[str] = []
    if has_ctrl:
        mods.append("Ctrl")
    if has_alt:
        mods.append("Alt")
    if has_shift:
        mods.append("Shift")

    return KeyChord(modifiers=frozenset(mods), key=key_name)


PointerCallback = Callable[[float, float, bool], None]


class GlobalInputFilter(QObject):
    """Single application-wide filter for shortcuts and edge-hover pointer tracking."""

    action_triggered = Signal(str)

    def __init__(
        self,
        registry: ShortcutRegistry,
        main_window: QWidget,
        pointer_callback: PointerCallback | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.registry = registry
        self.main_window = main_window
        self.pointer_callback = pointer_callback

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        etype = event.type()

        if etype in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        ):
            if self.pointer_callback is not None and self.main_window.isVisible():
                local_pos = self.main_window.mapFromGlobal(QCursor.pos())
                mouse_pressed = bool(QApplication.mouseButtons() != Qt.MouseButton.NoButton)
                self.pointer_callback(float(local_pos.x()), float(local_pos.y()), mouse_pressed)
            return False

        if etype in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            if not isinstance(event, QKeyEvent):
                return False
            if self.main_window.isMinimized():
                return False

            chord = qt_key_to_chord(event.modifiers(), event.key(), event.text())
            if chord is None:
                return False

            action = self.registry.resolve(chord)
            if action is None:
                return False

            if etype == QEvent.Type.ShortcutOverride:
                event.accept()
                return True

            if not event.isAutoRepeat():
                self.action_triggered.emit(action)
            event.accept()
            return True

        return False
