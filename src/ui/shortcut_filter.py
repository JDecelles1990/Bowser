"""Single QApplication-level shortcut and pointer-tracking event filter."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QCursor, QKeyEvent, QMouseEvent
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
    int(Qt.Key.Key_PageUp): "PageUp",
    int(Qt.Key.Key_PageDown): "PageDown",
    int(Qt.Key.Key_Equal): "=",
    int(Qt.Key.Key_Plus): "+",
    int(Qt.Key.Key_Minus): "-",
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_F1): "F1",
    int(Qt.Key.Key_F2): "F2",
    int(Qt.Key.Key_F3): "F3",
    int(Qt.Key.Key_F4): "F4",
    int(Qt.Key.Key_F5): "F5",
    int(Qt.Key.Key_F6): "F6",
    int(Qt.Key.Key_F7): "F7",
    int(Qt.Key.Key_F8): "F8",
    int(Qt.Key.Key_F9): "F9",
    int(Qt.Key.Key_F10): "F10",
    int(Qt.Key.Key_F11): "F11",
    int(Qt.Key.Key_F12): "F12",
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
    elif int(key) == int(Qt.Key.Key_Plus) and has_ctrl and not has_alt:
        # Main-keyboard Ctrl+Shift+= arrives as Key_Plus + Shift; normalize to Ctrl++.
        has_shift = False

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
MousePressCallback = Callable[[int, int], None]


class GlobalInputFilter(QObject):
    """Single application-wide filter for shortcuts and edge-hover pointer tracking."""

    action_triggered = Signal(str)

    def __init__(
        self,
        registry: ShortcutRegistry,
        main_window: QWidget,
        pointer_callback: PointerCallback | None = None,
        mouse_press_callback: MousePressCallback | None = None,
        window_provider: Callable[[], list[QWidget]] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.registry = registry
        self.main_window = main_window
        self.pointer_callback = pointer_callback
        self.mouse_press_callback = mouse_press_callback
        self.window_provider = window_provider

    def _managed_windows(self) -> list[QWidget]:
        if self.window_provider is not None:
            wins = list(self.window_provider())
            if wins:
                return wins
        return [self.main_window]

    def _active_target_window(self) -> QWidget:
        wins = self._managed_windows()
        active = QApplication.activeWindow()
        if active in wins:
            return active
        for w in wins:
            if w.isVisible() and not w.isMinimized():
                return w
        return self.main_window

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        etype = event.type()

        if etype == QEvent.Type.Leave:
            if self.window_provider is not None:
                if watched in self._managed_windows() and hasattr(watched, "handle_pointer_sample"):
                    watched.handle_pointer_sample(-1.0, -1.0, False)
                return False
            if watched is self.main_window:
                if self.pointer_callback is not None:
                    self.pointer_callback(-1.0, -1.0, False)
                return False

        if etype in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        ):
            if etype == QEvent.Type.MouseButtonPress and self.mouse_press_callback is not None:
                gpos = QCursor.pos()
                self.mouse_press_callback(gpos.x(), gpos.y())
            if etype == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
                target_win = self._active_target_window()
                if not self.registry.passthrough_enabled and not target_win.isMinimized():
                    btn = event.button()
                    if btn == Qt.MouseButton.BackButton:
                        if self.window_provider is not None and hasattr(target_win, "handle_action"):
                            target_win.handle_action("nav_back")
                        else:
                            self.action_triggered.emit("nav_back")
                        event.accept()
                        return True
                    if btn == Qt.MouseButton.ForwardButton:
                        if self.window_provider is not None and hasattr(target_win, "handle_action"):
                            target_win.handle_action("nav_forward")
                        else:
                            self.action_triggered.emit("nav_forward")
                        event.accept()
                        return True
            if self.window_provider is not None:
                gpos = QCursor.pos()
                mouse_pressed = bool(QApplication.mouseButtons() != Qt.MouseButton.NoButton)
                for win in self._managed_windows():
                    if not win.isVisible() or not hasattr(win, "handle_pointer_sample"):
                        continue
                    if win.frameGeometry().contains(gpos):
                        local_pos = win.mapFromGlobal(gpos)
                        win.handle_pointer_sample(float(local_pos.x()), float(local_pos.y()), mouse_pressed)
                    elif hasattr(win, "has_active_hover") and win.has_active_hover():
                        win.handle_pointer_sample(-1.0, -1.0, mouse_pressed)
                return False
            if self.pointer_callback is not None and self.main_window.isVisible():
                local_pos = self.main_window.mapFromGlobal(QCursor.pos())
                mouse_pressed = bool(QApplication.mouseButtons() != Qt.MouseButton.NoButton)
                self.pointer_callback(float(local_pos.x()), float(local_pos.y()), mouse_pressed)
            return False

        if etype in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            if not isinstance(event, QKeyEvent):
                return False
            target_win = self._active_target_window()
            if target_win.isMinimized():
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
                if self.window_provider is not None and hasattr(target_win, "handle_action"):
                    target_win.handle_action(action)
                else:
                    self.action_triggered.emit(action)
            event.accept()
            return True

        return False
