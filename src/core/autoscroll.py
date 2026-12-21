"""Pure-Python deterministic state machine for Middle-Down Proximity Auto-Scroll Rail."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum


class AutoScrollState(str, Enum):
    """Finite states for the bottom-center proximity auto-scroll hover rail."""

    IDLE = "IDLE"
    DWELLING = "DWELLING"
    ACTIVE = "ACTIVE"
    COOLING_DOWN = "COOLING_DOWN"


@dataclass(frozen=True, slots=True)
class AutoScrollConfig:
    """Geometry, timing, and quadratic velocity curve for bottom auto-scroll."""

    band_ratio: float = 0.30
    edge_px: int = 6
    dwell_ms: float = 180.0
    cooldown_ms: float = 250.0
    rail_min_width: float = 220.0
    rail_max_width: float = 420.0
    rail_height: float = 52.0
    deadband_top_px: float = 6.0
    min_speed: float = 70.0
    max_speed: float = 1400.0


class AutoScrollController:
    """Pure-Python dwell/proximity/instant-stop controller for auto-scrolling."""

    def __init__(self, config: AutoScrollConfig | None = None) -> None:
        self.config = config or AutoScrollConfig()
        self.enabled: bool = True
        self._state: AutoScrollState = AutoScrollState.IDLE
        self._dwell_started_ms: float | None = None
        self._cooldown_started_ms: float | None = None
        self._proximity: float = 0.0
        self._speed_px_per_sec: float = 0.0
        self._last_y: float = 0.0
        self._last_win_h: float = 0.0

    @property
    def state(self) -> AutoScrollState:
        return self._state

    @property
    def proximity(self) -> float:
        return self._proximity

    @property
    def speed_px_per_sec(self) -> float:
        return self._speed_px_per_sec

    @property
    def is_rail_visible(self) -> bool:
        return self._state in (AutoScrollState.ACTIVE, AutoScrollState.COOLING_DOWN)

    @property
    def is_scrolling(self) -> bool:
        return self._state == AutoScrollState.ACTIVE and self._speed_px_per_sec > 0.0

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self.reset()

    def set_max_speed(self, max_speed: float) -> None:
        clamped = max(200.0, min(4000.0, float(max_speed)))
        self.config = replace(self.config, max_speed=clamped)

    def needs_tick(self) -> bool:
        """Return True while a dwell or fade-out cooldown transition is pending."""
        return self._state in (AutoScrollState.DWELLING, AutoScrollState.COOLING_DOWN)

    def rail_rect(self, win_w: float, win_h: float) -> tuple[float, float, float, float]:
        """Return (x, y, width, height) of the centered bottom auto-scroll rail."""
        if win_w <= 0 or win_h <= 0:
            return (0.0, 0.0, 0.0, 0.0)
        rw = max(
            self.config.rail_min_width,
            min(self.config.rail_max_width, win_w * self.config.band_ratio),
        )
        rw = min(rw, win_w)
        rh = min(self.config.rail_height, win_h)
        rx = (win_w - rw) / 2.0
        ry = win_h - rh
        return (rx, ry, rw, rh)

    def is_in_trigger_zone(self, x: float, y: float, win_w: float, win_h: float) -> bool:
        """Return True if pointer is inside middle 30% width, bottom 6px rim."""
        if win_w <= 0 or win_h <= 0:
            return False
        if x < 0 or y < 0 or x > win_w or y > win_h:
            return False
        band_w = win_w * self.config.band_ratio
        left = (win_w - band_w) / 2.0
        right = left + band_w
        return left <= x <= right and y >= (win_h - self.config.edge_px)

    def is_in_rail(self, x: float, y: float, win_w: float, win_h: float) -> bool:
        """Return True if pointer lies inside the active bottom auto-scroll rail bounds."""
        if win_w <= 0 or win_h <= 0:
            return False
        if x < 0 or y < 0 or x > win_w or y > win_h:
            return False
        rx, ry, rw, rh = self.rail_rect(win_w, win_h)
        return (rx <= x <= rx + rw) and (ry <= y <= ry + rh)

    def compute_proximity_and_speed(self, y: float, win_h: float) -> tuple[float, float]:
        """Compute normalized proximity p in [0, 1] and quadratic speed (px/s)."""
        rail_top = win_h - self.config.rail_height
        active_top = rail_top + self.config.deadband_top_px
        active_span = max(1.0, win_h - active_top)
        if y <= active_top:
            return (0.0, 0.0)
        p = max(0.0, min(1.0, (y - active_top) / active_span))
        speed = self.config.min_speed + (self.config.max_speed - self.config.min_speed) * (p**2.0)
        return (p, speed)

    def on_pointer(
        self,
        x: float,
        y: float,
        win_w: float,
        win_h: float,
        now_ms: float,
        *,
        mouse_pressed: bool = False,
        suppressed: bool = False,
    ) -> AutoScrollState:
        """Advance state machine from a pointer sample at `now_ms`."""
        self.tick(now_ms)
        self._last_y = y
        self._last_win_h = win_h

        if not self.enabled or suppressed or mouse_pressed:
            if self._state == AutoScrollState.ACTIVE:
                self._enter_cooldown(now_ms)
            elif self._state == AutoScrollState.DWELLING:
                self._state = AutoScrollState.IDLE
                self._dwell_started_ms = None
            return self._state

        in_trigger = self.is_in_trigger_zone(x, y, win_w, win_h)
        in_rail = self.is_in_rail(x, y, win_w, win_h)

        if self._state == AutoScrollState.IDLE:
            if in_trigger:
                self._state = AutoScrollState.DWELLING
                self._dwell_started_ms = now_ms
            return self._state

        if self._state == AutoScrollState.DWELLING:
            if not in_trigger:
                self._state = AutoScrollState.IDLE
                self._dwell_started_ms = None
                return self._state
            if (
                self._dwell_started_ms is not None
                and (now_ms - self._dwell_started_ms) >= self.config.dwell_ms
            ):
                self._activate(y, win_h)
            return self._state

        if self._state == AutoScrollState.ACTIVE:
            if not in_rail:
                # Immediate 0ms scroll cutoff on rail/window exit.
                self._enter_cooldown(now_ms)
            else:
                self._proximity, self._speed_px_per_sec = self.compute_proximity_and_speed(
                    y, win_h
                )
            return self._state

        return self._state

    def tick(self, now_ms: float) -> AutoScrollState:
        """Evaluate pending dwell or fade-out cooldown timers at `now_ms`."""
        if self._state == AutoScrollState.DWELLING:
            if (
                self._dwell_started_ms is not None
                and (now_ms - self._dwell_started_ms) >= self.config.dwell_ms
            ):
                self._activate(self._last_y, self._last_win_h)
            return self._state

        if self._state == AutoScrollState.COOLING_DOWN:
            if (
                self._cooldown_started_ms is not None
                and (now_ms - self._cooldown_started_ms) >= self.config.cooldown_ms
            ):
                self._state = AutoScrollState.IDLE
                self._cooldown_started_ms = None
                self._proximity = 0.0
                self._speed_px_per_sec = 0.0
            return self._state

        return self._state

    def _activate(self, y: float, win_h: float) -> None:
        self._state = AutoScrollState.ACTIVE
        self._dwell_started_ms = None
        self._cooldown_started_ms = None
        self._proximity, self._speed_px_per_sec = self.compute_proximity_and_speed(y, win_h)

    def _enter_cooldown(self, now_ms: float) -> None:
        self._dwell_started_ms = None
        self._proximity = 0.0
        self._speed_px_per_sec = 0.0
        self._cooldown_started_ms = now_ms
        self._state = AutoScrollState.COOLING_DOWN

    def stop_now(self, now_ms: float | None = None) -> AutoScrollState:
        """Immediately cut scroll velocity to 0 px/s."""
        if self._state == AutoScrollState.ACTIVE and now_ms is not None:
            self._enter_cooldown(now_ms)
        else:
            self.reset()
        return self._state

    def reset(self) -> None:
        """Unconditionally reset to IDLE with zero velocity and cleared timers."""
        self._state = AutoScrollState.IDLE
        self._dwell_started_ms = None
        self._cooldown_started_ms = None
        self._proximity = 0.0
        self._speed_px_per_sec = 0.0
