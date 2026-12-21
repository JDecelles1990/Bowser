"""Pure-Python deterministic edge-hover state machine."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Literal

EdgeKind = Literal["top_center", "middle_right", "middle_left"]
RectTuple = tuple[float, float, float, float]


class HoverState(str, Enum):
    """Finite states for floating edge-triggered overlays."""

    HIDDEN = "HIDDEN"
    DWELLING = "DWELLING"
    VISIBLE = "VISIBLE"
    FOCUS_LOCKED = "FOCUS_LOCKED"
    COOLING_DOWN = "COOLING_DOWN"


@dataclass(frozen=True, slots=True)
class HoverZoneConfig:
    """Geometry and timing configuration for an edge-hover trigger zone."""

    name: str
    edge: EdgeKind
    band_ratio: float
    edge_px: int = 6
    dwell_ms: float = 220.0
    exit_grace_ms: float = 350.0
    cooldown_ms: float = 250.0
    suppress_while_mouse_pressed: bool = False


def top_center_zone() -> HoverZoneConfig:
    """Create config for the Top-Center Glass Pill hotspot (middle 30% width, y <= 6px)."""
    return HoverZoneConfig(
        name="top_center",
        edge="top_center",
        band_ratio=0.30,
        edge_px=6,
        dwell_ms=220.0,
        exit_grace_ms=350.0,
        cooldown_ms=250.0,
        suppress_while_mouse_pressed=False,
    )


def middle_right_zone() -> HoverZoneConfig:
    """Create config for the Middle-Right Side-App hotspot (middle 25% height, x >= w - 6px)."""
    return HoverZoneConfig(
        name="middle_right",
        edge="middle_right",
        band_ratio=0.25,
        edge_px=6,
        dwell_ms=220.0,
        exit_grace_ms=350.0,
        cooldown_ms=250.0,
        suppress_while_mouse_pressed=True,
    )


def middle_left_zone() -> HoverZoneConfig:
    """Create config for the Middle-Left Tab Rail hotspot (middle 25% height, x <= 6px)."""
    return HoverZoneConfig(
        name="middle_left",
        edge="middle_left",
        band_ratio=0.25,
        edge_px=6,
        dwell_ms=220.0,
        exit_grace_ms=350.0,
        cooldown_ms=250.0,
        suppress_while_mouse_pressed=True,
    )


def rect_contains(rect: RectTuple, x: float, y: float) -> bool:
    """Return True if point (x, y) lies inside (rx, ry, rw, rh)."""
    rx, ry, rw, rh = rect
    return rw > 0 and rh > 0 and rx <= x <= rx + rw and ry <= y <= ry + rh


def bridge_rect(rail_rect: RectTuple, card_rect: RectTuple) -> RectTuple | None:
    """Return the horizontal gap rect connecting rail_rect's right edge to card_rect's left edge."""
    if rail_rect[2] <= 0 or rail_rect[3] <= 0 or card_rect[2] <= 0 or card_rect[3] <= 0:
        return None
    left = rail_rect[0] + rail_rect[2]
    right = card_rect[0]
    if right <= left:
        return None
    return (left, card_rect[1], right - left, card_rect[3])


def point_in_overlay_union(x: float, y: float, rects: Iterable[RectTuple]) -> bool:
    """Return True if point (x, y) lies inside any rect in `rects`."""
    return any(rect_contains(r, x, y) for r in rects)


class EdgeHoverController:
    """Deterministic dwell/grace/cooldown state machine for edge overlays."""

    def __init__(self, config: HoverZoneConfig) -> None:
        self.config = config
        self._state: HoverState = HoverState.HIDDEN
        self._dwell_started_ms: float | None = None
        self._grace_started_ms: float | None = None
        self._cooldown_started_ms: float | None = None

    @property
    def state(self) -> HoverState:
        """Return the current HoverState."""
        return self._state

    @property
    def is_overlay_visible(self) -> bool:
        """Return True when the overlay should be shown to the user."""
        return self._state in (HoverState.VISIBLE, HoverState.FOCUS_LOCKED)

    def needs_tick(self) -> bool:
        """Return True when a time-based transition is pending."""
        if self._state in (HoverState.DWELLING, HoverState.COOLING_DOWN):
            return True
        return self._state == HoverState.VISIBLE and self._grace_started_ms is not None

    def is_in_trigger_zone(self, x: float, y: float, win_w: float, win_h: float) -> bool:
        """Return True if pointer (x, y) is inside the configured edge trigger band."""
        if win_w <= 0 or win_h <= 0:
            return False
        if x < 0 or y < 0 or x > win_w or y > win_h:
            return False

        if self.config.edge == "top_center":
            band_w = win_w * self.config.band_ratio
            left = (win_w - band_w) / 2.0
            right = left + band_w
            return left <= x <= right and y <= self.config.edge_px

        if self.config.edge == "middle_right":
            band_h = win_h * self.config.band_ratio
            top = (win_h - band_h) / 2.0
            bottom = top + band_h
            return x >= (win_w - self.config.edge_px) and top <= y <= bottom

        if self.config.edge == "middle_left":
            band_h = win_h * self.config.band_ratio
            top = (win_h - band_h) / 2.0
            bottom = top + band_h
            return x <= self.config.edge_px and top <= y <= bottom

        return False

    def on_pointer(
        self,
        x: float,
        y: float,
        win_w: float,
        win_h: float,
        now_ms: float,
        *,
        inside_overlay: bool = False,
        mouse_pressed: bool = False,
    ) -> HoverState:
        """Advance state based on a pointer sample at timestamp `now_ms`."""
        self.tick(now_ms)

        suppressed = self.config.suppress_while_mouse_pressed and mouse_pressed
        in_trigger = (not suppressed) and self.is_in_trigger_zone(x, y, win_w, win_h)

        if self._state == HoverState.COOLING_DOWN:
            return self._state

        if self._state == HoverState.FOCUS_LOCKED:
            return self._state

        if self._state == HoverState.HIDDEN:
            if in_trigger:
                self._state = HoverState.DWELLING
                self._dwell_started_ms = now_ms
            return self._state

        if self._state == HoverState.DWELLING:
            if suppressed or not in_trigger:
                self._state = HoverState.HIDDEN
                self._dwell_started_ms = None
                return self._state
            if (
                self._dwell_started_ms is not None
                and (now_ms - self._dwell_started_ms) >= self.config.dwell_ms
            ):
                self._state = HoverState.VISIBLE
                self._dwell_started_ms = None
                self._grace_started_ms = None
            return self._state

        if self._state == HoverState.VISIBLE:
            # Stay visible while inside overlay or inside trigger zone (unless suppressed while dragging outside overlay).
            if inside_overlay or in_trigger:
                self._grace_started_ms = None
            elif self._grace_started_ms is None:
                self._grace_started_ms = now_ms
            return self._state

        return self._state

    def tick(self, now_ms: float) -> HoverState:
        """Evaluate elapsed dwell, exit grace, and cooldown timers at `now_ms`."""
        if self._state == HoverState.COOLING_DOWN:
            if (
                self._cooldown_started_ms is not None
                and (now_ms - self._cooldown_started_ms) >= self.config.cooldown_ms
            ):
                self._state = HoverState.HIDDEN
                self._cooldown_started_ms = None
            return self._state

        if self._state == HoverState.DWELLING:
            if (
                self._dwell_started_ms is not None
                and (now_ms - self._dwell_started_ms) >= self.config.dwell_ms
            ):
                self._state = HoverState.VISIBLE
                self._dwell_started_ms = None
                self._grace_started_ms = None
            return self._state

        if self._state == HoverState.VISIBLE:
            if (
                self._grace_started_ms is not None
                and (now_ms - self._grace_started_ms) >= self.config.exit_grace_ms
            ):
                self._state = HoverState.HIDDEN
                self._grace_started_ms = None
            return self._state

        return self._state

    def lock_focus(self) -> HoverState:
        """Pin overlay open while interactive input/menu has focus."""
        self._dwell_started_ms = None
        self._grace_started_ms = None
        self._cooldown_started_ms = None
        self._state = HoverState.FOCUS_LOCKED
        return self._state

    def unlock_focus(self, now_ms: float, *, start_exit_grace: bool = True) -> HoverState:
        """Release focus lock back to VISIBLE (optionally starting exit grace)."""
        if self._state != HoverState.FOCUS_LOCKED:
            return self._state
        self._state = HoverState.VISIBLE
        self._grace_started_ms = now_ms if start_exit_grace else None
        return self._state

    def dismiss(self, now_ms: float) -> HoverState:
        """Immediately hide overlay and enter cooldown to prevent re-trigger flicker."""
        self._dwell_started_ms = None
        self._grace_started_ms = None
        self._cooldown_started_ms = now_ms
        self._state = HoverState.COOLING_DOWN
        return self._state

    def reset(self) -> None:
        """Reset state machine unconditionally to HIDDEN."""
        self._state = HoverState.HIDDEN
        self._dwell_started_ms = None
        self._grace_started_ms = None
        self._cooldown_started_ms = None
