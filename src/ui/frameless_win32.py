"""Windows WM_NCHITTEST frameless border-resize helper."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QWidget

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_F8 = 0x77
BOWSER_TOGGLE_HOTKEY_ID = 0xB05E

GWL_STYLE = -16
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
SNAP_STYLE_MASK = WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
MONITOR_DEFAULTTONEAREST = 2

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


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [
        ("rgrc", _RECT * 3),
        ("lppos", ctypes.c_void_p),
    ]


def compute_snap_window_style(current_style: int) -> int:
    """Return unsigned Win32 GWL_STYLE with Aero Snap / Win+Arrow flags enabled."""
    unsigned = current_style & 0xFFFFFFFF
    return (unsigned & ~WS_POPUP) | SNAP_STYLE_MASK


def enable_win32_snap_styles(widget: QWidget) -> bool:
    """Restore Win32 frame/snap styles on a frameless Qt window so Win+Arrows and Aero Snap work."""
    if sys.platform != "win32" or widget.isFullScreen():
        return False
    app = QApplication.instance()
    if app is None or app.platformName() != "windows":
        return False
    try:
        hwnd = wintypes.HWND(int(widget.winId()))
        u32 = ctypes.windll.user32
        current = u32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF
        updated = compute_snap_window_style(current)
        if current == updated:
            return True
        signed = updated if updated < 0x80000000 else updated - 0x100000000
        u32.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(signed).value)
        u32.SetWindowPos(
            hwnd,
            None,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


def process_nccalcsize_event(
    widget: QWidget,
    event_type: object,
    message: object,
) -> tuple[bool, int]:
    """Strip native title bar/frame on WM_NCCALCSIZE while clamping maximized rect to rcWork."""
    if sys.platform != "win32":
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
    if msg.message != WM_NCCALCSIZE or not msg.wParam:
        return False, 0
    try:
        params = _NCCALCSIZE_PARAMS.from_address(int(msg.lParam))
        u32 = ctypes.windll.user32
        if u32.IsZoomed(msg.hwnd) and not widget.isFullScreen():
            monitor = u32.MonitorFromWindow(msg.hwnd, MONITOR_DEFAULTTONEAREST)
            mi = _MONITORINFO()
            mi.cbSize = ctypes.sizeof(_MONITORINFO)
            if u32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
                params.rgrc[0] = mi.rcWork
    except Exception:
        pass
    return True, 0


def handle_win32_nchittest(
    frame_rect: QRect,
    global_x: int,
    global_y: int,
    *,
    rim_px: int = 6,
    corner_px: int = 12,
    left_band_exempt: tuple[int, int] | None = None,
    right_band_exempt: tuple[int, int] | None = None,
    top_band_exempt: tuple[int, int] | None = None,
    bottom_band_exempt: tuple[int, int] | None = None,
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

    if on_left_rim and left_band_exempt is not None:
        band_top, band_bottom = left_band_exempt
        if band_top <= global_y <= band_bottom:
            on_left_rim = False

    if on_right_rim and right_band_exempt is not None:
        band_top, band_bottom = right_band_exempt
        if band_top <= global_y <= band_bottom:
            on_right_rim = False

    if on_top_rim and top_band_exempt is not None:
        band_left, band_right = top_band_exempt
        if band_left <= global_x <= band_right:
            on_top_rim = False

    if on_bottom_rim and bottom_band_exempt is not None:
        band_left, band_right = bottom_band_exempt
        if band_left <= global_x <= band_right:
            on_bottom_rim = False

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
    left_band_exempt: tuple[int, int] | None = None,
    right_band_exempt: tuple[int, int] | None = None,
    top_band_exempt: tuple[int, int] | None = None,
    bottom_band_exempt: tuple[int, int] | None = None,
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
        left_band_exempt=left_band_exempt,
        right_band_exempt=right_band_exempt,
        top_band_exempt=top_band_exempt,
        bottom_band_exempt=bottom_band_exempt,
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
