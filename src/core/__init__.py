"""Pure-Python core package for Bowser."""

from src.core.hover import (
    EdgeHoverController,
    EdgeKind,
    HoverState,
    HoverZoneConfig,
    middle_right_zone,
    top_center_zone,
)
from src.core.models import (
    ArchivedMission,
    Favorite,
    SideApp,
    SideAppViewMode,
    Tab,
    Workspace,
    WorkspaceKind,
)
from src.core.shortcuts import (
    FORBIDDEN_CHORDS,
    PASSTHROUGH_TOGGLE_ACTION,
    PASSTHROUGH_TOGGLE_CHORD,
    KeyChord,
    ShortcutBinding,
    ShortcutRegistry,
)
from src.core.viewport import ViewportFactory, ViewportProtocol, normalize_url_input

__all__ = [
    "ArchivedMission",
    "EdgeHoverController",
    "EdgeKind",
    "FORBIDDEN_CHORDS",
    "Favorite",
    "HoverState",
    "HoverZoneConfig",
    "KeyChord",
    "PASSTHROUGH_TOGGLE_ACTION",
    "PASSTHROUGH_TOGGLE_CHORD",
    "ShortcutBinding",
    "ShortcutRegistry",
    "SideApp",
    "SideAppViewMode",
    "Tab",
    "ViewportFactory",
    "ViewportProtocol",
    "Workspace",
    "WorkspaceKind",
    "middle_right_zone",
    "normalize_url_input",
    "top_center_zone",
]
