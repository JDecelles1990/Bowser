"""Windows WM_NCHITTEST frameless border-resize helper."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QWidget

WM_NCHITTEST = 0x0084
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_F8 = 0x77
BOWSER_TOGGLE_HOTKEY_ID = 0xB05E

HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


def handle_win32_nchittest(
    frame_rect: QRect,
    global_x: int,
    global_y: int,
    *,
    rim_px: int = 6,
    corner_px: int = 12,
) -> int | None:
    """Compute Win32 HT* border resize hit-test code for a frameless window rect."""
    left = frame_rect.left()
    right = frame_rect.right()
    top = frame_rect.top()
    bottom = frame_rect.bottom()

    on_left_rim = left <= global_x < left + rim_px
    on_right_rim = right - rim_px < global_x <= right
    on_top_rim = top <= global_y < top + rim_px
    on_bottom_rim = bottom - rim_px < global_y <= bottom

    in_left_corner = left <= global_x < left + corner_px
    in_right_corner = right - corner_px < global_x <= right
    in_top_corner = top <= global_y < top + corner_px
    in_bottom_corner = bottom - corner_px < global_y <= bottom

    if (on_top_rim and in_left_corner) or (on_left_rim and in_top_corner):
        return HTTOPLEFT
    if (on_top_rim and in_right_corner) or (on_right_rim and in_top_corner):
        return HTTOPRIGHT
    if (on_bottom_rim and in_left_corner) or (on_left_rim and in_bottom_corner):
        return HTBOTTOMLEFT
    if (on_bottom_rim and in_right_corner) or (on_right_rim and in_bottom_corner):
        return HTBOTTOMRIGHT

    if on_left_rim:
        return HTLEFT
    if on_right_rim:
        return HTRIGHT
    if on_top_rim:
        return HTTOP
    if on_bottom_rim:
        return HTBOTTOM
    return None


def process_native_event(
    widget: QWidget,
    event_type: object,
    message: object,
    *,
    rim_px: int = 6,
    corner_px: int = 12,
) -> tuple[bool, int]:
    """Handle Windows WM_NCHITTEST messages for frameless resizing."""
    if sys.platform != "win32" or widget.isMaximized():
        return False, 0

    try:
        etype = bytes(event_type) if not isinstance(event_type, bytes) else event_type
    except Exception:
        return False, 0

    if etype != b"windows_generic_MSG":
        return False, 0

    try:
        msg = _MSG.from_address(int(message))
    except Exception:
        return False, 0

    if msg.message != WM_NCHITTEST:
        return False, 0

    # Signed 16-bit screen coordinates packed in lParam (multi-monitor safe).
    raw_x = ctypes.c_short(msg.lParam & 0xFFFF).value
    raw_y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
    dpr = widget.devicePixelRatioF() or 1.0
    logical_x = int(round(raw_x / dpr))
    logical_y = int(round(raw_y / dpr))

    hit = handle_win32_nchittest(
        widget.frameGeometry(),
        logical_x,
        logical_y,
        rim_px=rim_px,
        corner_px=corner_px,
    )
    if hit is not None:
        return True, hit
    return False, 0


def register_global_hotkey(hwnd: int, hotkey_id: int = BOWSER_TOGGLE_HOTKEY_ID) -> bool:
    """Register global Alt+F8 Win32 hotkey (`RegisterHotKey`) for showing/hiding Bowser."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        return bool(
            ctypes.windll.user32.RegisterHotKey(
                wintypes.HWND(hwnd),
                int(hotkey_id),
                MOD_ALT | MOD_NOREPEAT,
                VK_F8,
            )
        )
    except Exception:
        return False


def unregister_global_hotkey(hwnd: int, hotkey_id: int = BOWSER_TOGGLE_HOTKEY_ID) -> bool:
    """Unregister the global Alt+F8 Win32 hotkey."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        return bool(ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(hwnd), int(hotkey_id)))
    except Exception:
        return False


def is_hotkey_native_event(
    event_type: object,
    message: object,
    hotkey_id: int = BOWSER_TOGGLE_HOTKEY_ID,
) -> bool:
    """Return True when a native Win32 event is `WM_HOTKEY` for `hotkey_id`."""
    if sys.platform != "win32":
        return False
    try:
        etype = bytes(event_type) if not isinstance(event_type, bytes) else event_type
    except Exception:
        return False
    if etype != b"windows_generic_MSG":
        return False
    try:
        msg = _MSG.from_address(int(message))
    except Exception:
        return False
    return msg.message == WM_HOTKEY and int(msg.wParam) == int(hotkey_id)


def bring_window_to_front(hwnd: int) -> None:
    """Ask Win32 to focus the restored window when summoned via global hotkey."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        ctypes.windll.user32.SetForegroundWindow(wintypes.HWND(hwnd))
    except Exception:
        pass
