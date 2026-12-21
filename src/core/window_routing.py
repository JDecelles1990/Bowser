"""Pure-Python window-open routing policy for createWindow (zero Qt/SQLite imports)."""

from __future__ import annotations

from typing import Literal

WindowOpenKind = Literal["new_tab", "background_tab", "popup_dialog", "new_window"]
WindowRouteAction = Literal[
    "OPEN_FOREGROUND_TAB",
    "OPEN_BACKGROUND_TAB",
    "OPEN_POPUP_DIALOG",
    "DENY_POPUP_CAP",
]

DEFAULT_MAX_POPUPS = 6


def route_window_open(
    kind: WindowOpenKind,
    *,
    open_popup_count: int = 0,
    max_popups: int = DEFAULT_MAX_POPUPS,
) -> WindowRouteAction:
    """Map a browser window-open request into an explicit Bowser routing action."""
    if kind == "background_tab":
        return "OPEN_BACKGROUND_TAB"
    if kind == "popup_dialog":
        if open_popup_count >= max(1, max_popups):
            return "DENY_POPUP_CAP"
        return "OPEN_POPUP_DIALOG"
    return "OPEN_FOREGROUND_TAB"
