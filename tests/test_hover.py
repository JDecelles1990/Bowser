"""Deterministic unit tests for EdgeHoverController state machine."""

from __future__ import annotations

from src.core.hover import (
    EdgeHoverController,
    HoverState,
    bridge_rect,
    middle_left_zone,
    middle_right_zone,
    point_in_overlay_union,
    top_center_zone,
)


def test_top_center_geometry_and_dwell_lifecycle() -> None:
    ctrl = EdgeHoverController(top_center_zone())
    w, h = 1000.0, 800.0
    # Middle 30% of 1000px is [350, 650], y <= 6
    assert ctrl.is_in_trigger_zone(500.0, 4.0, w, h) is True
    assert ctrl.is_in_trigger_zone(349.0, 4.0, w, h) is False
    assert ctrl.is_in_trigger_zone(651.0, 4.0, w, h) is False
    assert ctrl.is_in_trigger_zone(500.0, 7.0, w, h) is False

    # Enter trigger zone -> DWELLING
    assert ctrl.on_pointer(500.0, 2.0, w, h, now_ms=1000) == HoverState.DWELLING
    assert ctrl.is_overlay_visible is False

    # Before 220ms -> still DWELLING
    assert ctrl.tick(1219) == HoverState.DWELLING
    assert ctrl.is_overlay_visible is False

    # At 220ms -> VISIBLE
    assert ctrl.tick(1220) == HoverState.VISIBLE
    assert ctrl.is_overlay_visible is True

    # Leave trigger & overlay -> starts 350ms exit grace
    assert ctrl.on_pointer(500.0, 200.0, w, h, now_ms=1300, inside_overlay=False) == HoverState.VISIBLE
    assert ctrl.tick(1649) == HoverState.VISIBLE

    # Re-enter overlay cancels exit grace
    assert ctrl.on_pointer(500.0, 20.0, w, h, now_ms=1649, inside_overlay=True) == HoverState.VISIBLE
    assert ctrl.tick(2000) == HoverState.VISIBLE

    # Leave again and let 350ms expire -> HIDDEN
    assert ctrl.on_pointer(500.0, 300.0, w, h, now_ms=2100, inside_overlay=False) == HoverState.VISIBLE
    assert ctrl.tick(2450) == HoverState.HIDDEN
    assert ctrl.is_overlay_visible is False


def test_top_center_abandon_dwell_early_and_cooldown() -> None:
    ctrl = EdgeHoverController(top_center_zone())
    w, h = 1000.0, 800.0

    # Enter then leave before 220ms -> HIDDEN immediately
    assert ctrl.on_pointer(500.0, 2.0, w, h, now_ms=0) == HoverState.DWELLING
    assert ctrl.on_pointer(500.0, 50.0, w, h, now_ms=100) == HoverState.HIDDEN

    # Reach VISIBLE then dismiss -> COOLING_DOWN for 250ms
    ctrl.on_pointer(500.0, 2.0, w, h, now_ms=200)
    assert ctrl.tick(420) == HoverState.VISIBLE
    assert ctrl.dismiss(500) == HoverState.COOLING_DOWN
    assert ctrl.is_overlay_visible is False

    # Re-entering during cooldown must NOT start dwelling
    assert ctrl.on_pointer(500.0, 2.0, w, h, now_ms=600) == HoverState.COOLING_DOWN
    # After 250ms cooldown expires -> HIDDEN, then next pointer sample can dwell
    assert ctrl.tick(750) == HoverState.HIDDEN
    assert ctrl.on_pointer(500.0, 2.0, w, h, now_ms=760) == HoverState.DWELLING


def test_focus_lock_prevents_auto_hide() -> None:
    ctrl = EdgeHoverController(top_center_zone())
    w, h = 1000.0, 800.0
    ctrl.on_pointer(500.0, 2.0, w, h, now_ms=0)
    assert ctrl.tick(220) == HoverState.VISIBLE

    assert ctrl.lock_focus() == HoverState.FOCUS_LOCKED
    assert ctrl.on_pointer(10.0, 500.0, w, h, now_ms=500) == HoverState.FOCUS_LOCKED
    assert ctrl.tick(5000) == HoverState.FOCUS_LOCKED

    assert ctrl.unlock_focus(5100, start_exit_grace=True) == HoverState.VISIBLE
    assert ctrl.tick(5450) == HoverState.HIDDEN


def test_middle_right_geometry_and_mouse_drag_suppression() -> None:
    ctrl = EdgeHoverController(middle_right_zone())
    w, h = 1000.0, 800.0
    # Middle 25% of 800px is [300, 500], x >= 994
    assert ctrl.is_in_trigger_zone(996.0, 400.0, w, h) is True
    assert ctrl.is_in_trigger_zone(993.0, 400.0, w, h) is False
    assert ctrl.is_in_trigger_zone(996.0, 299.0, w, h) is False
    assert ctrl.is_in_trigger_zone(996.0, 501.0, w, h) is False

    # Mouse button pressed (e.g. scrollbar drag) suppresses entry
    assert ctrl.on_pointer(998.0, 400.0, w, h, now_ms=0, mouse_pressed=True) == HoverState.HIDDEN
    assert ctrl.tick(500) == HoverState.HIDDEN

    # Start dwelling without mouse pressed, then press mouse -> cancels dwell immediately
    assert ctrl.on_pointer(998.0, 400.0, w, h, now_ms=600, mouse_pressed=False) == HoverState.DWELLING
    assert ctrl.on_pointer(998.0, 400.0, w, h, now_ms=700, mouse_pressed=True) == HoverState.HIDDEN
    assert ctrl.tick(1000) == HoverState.HIDDEN

    # Release mouse and dwell full 220ms -> VISIBLE
    assert ctrl.on_pointer(998.0, 400.0, w, h, now_ms=1100, mouse_pressed=False) == HoverState.DWELLING
    assert ctrl.tick(1320) == HoverState.VISIBLE


def test_middle_left_geometry_drag_suppression_and_overlay_union() -> None:
    ctrl = EdgeHoverController(middle_left_zone())
    w, h = 1000.0, 800.0
    # Middle 25% of 800px is [300, 500], x <= 6
    assert ctrl.is_in_trigger_zone(4.0, 400.0, w, h) is True
    assert ctrl.is_in_trigger_zone(7.0, 400.0, w, h) is False
    assert ctrl.is_in_trigger_zone(4.0, 299.0, w, h) is False
    assert ctrl.is_in_trigger_zone(4.0, 501.0, w, h) is False

    # Mouse drag suppresses entry
    assert ctrl.on_pointer(2.0, 400.0, w, h, now_ms=0, mouse_pressed=True) == HoverState.HIDDEN
    assert ctrl.tick(500) == HoverState.HIDDEN

    # Dwell 220ms -> VISIBLE
    assert ctrl.on_pointer(2.0, 400.0, w, h, now_ms=600, mouse_pressed=False) == HoverState.DWELLING
    assert ctrl.tick(819) == HoverState.DWELLING
    assert ctrl.tick(820) == HoverState.VISIBLE

    # Combined rail + horizontal bridge + preview card continuity
    rail_rect = (10.0, 250.0, 60.0, 300.0)
    card_rect = (78.0, 260.0, 300.0, 240.0)
    gap = bridge_rect(rail_rect, card_rect)
    assert gap == (70.0, 260.0, 8.0, 240.0)
    union = [rail_rect, card_rect, gap]

    # Moving tile -> bridge -> card stays inside union and never starts exit grace
    for t, (px, py) in [(850, (40.0, 300.0)), (900, (74.0, 300.0)), (950, (160.0, 320.0))]:
        inside = point_in_overlay_union(px, py, union)
        assert inside is True
        assert ctrl.on_pointer(px, py, w, h, now_ms=t, inside_overlay=inside) == HoverState.VISIBLE
        assert ctrl.needs_tick() is False

    # Leaving union starts 350ms grace, then hides
    assert ctrl.on_pointer(600.0, 400.0, w, h, now_ms=1000, inside_overlay=False) == HoverState.VISIBLE
    assert ctrl.tick(1349) == HoverState.VISIBLE
    assert ctrl.tick(1350) == HoverState.HIDDEN

    # Dismiss triggers 250ms cooldown
    assert ctrl.dismiss(1400) == HoverState.COOLING_DOWN
    assert ctrl.on_pointer(2.0, 400.0, w, h, now_ms=1500) == HoverState.COOLING_DOWN
    assert ctrl.tick(1650) == HoverState.HIDDEN

    # Bridge is None when card overlaps rail or has zero dimensions
    assert bridge_rect(rail_rect, (65.0, 260.0, 300.0, 240.0)) is None
    assert bridge_rect(rail_rect, (80.0, 260.0, 0.0, 240.0)) is None
