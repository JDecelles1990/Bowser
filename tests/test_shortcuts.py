"""Tests for ShortcutRegistry, hands-off protection, Windows AltGr guard, and README sync."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from src.core.shortcuts import FORBIDDEN_CHORDS, KeyChord, ShortcutRegistry
from src.ui.shortcut_filter import is_altgr_key_event, qt_key_to_chord


def test_default_three_tier_bindings() -> None:
    reg = ShortcutRegistry()

    # Tier 1
    assert reg.resolve("Ctrl+L") == "focus_url_bar"
    assert reg.resolve("Ctrl+T") == "new_tab"
    assert reg.resolve("Ctrl+W") == "close_tab"
    assert reg.resolve("Ctrl+Shift+T") == "reopen_closed_tab"
    assert reg.resolve("Ctrl+R") == "reload_active_tab"
    assert reg.resolve("Alt+Left") == "nav_back"
    assert reg.resolve("Alt+Right") == "nav_forward"
    assert reg.resolve("Ctrl+Tab") == "next_tab"
    assert reg.resolve("Ctrl+Shift+Tab") == "prev_tab"
    for idx in range(1, 10):
        assert reg.resolve(f"Ctrl+{idx}") == f"jump_tab_{idx}"
    assert reg.resolve("Alt+O") == "toggle_overview"
    assert reg.resolve("Esc") == "dismiss_overlay"

    # Tier 2 (includes Alt+R = side pane, Alt+S = split view adjustment)
    for idx in range(1, 10):
        assert reg.resolve(f"Alt+{idx}") == f"switch_workspace_{idx}"
    assert reg.resolve("Alt+N") == "new_ephemeral_workspace"
    assert reg.resolve("Alt+R") == "toggle_side_pane"
    assert reg.resolve("Alt+S") == "toggle_split_view"
    assert reg.resolve("Alt+H") == "hibernate_workspace"

    # Tier 3
    assert reg.resolve("Ctrl+Alt+P") == "toggle_passthrough"
    assert reg.resolve("Ctrl+Alt+R") == "toggle_read_only_shield"
    assert reg.resolve("Ctrl+Alt+M") == "toggle_web_memory"
    assert reg.resolve("Ctrl+Alt+I") == "toggle_ai_popover"
    assert reg.resolve("Ctrl+Alt+S") == "capture_sanitized_evidence"
    assert reg.resolve("Ctrl+Alt+K") == "toggle_command_palette"
    assert reg.resolve("Alt+F8") == "toggle_window_visibility"


def test_forbidden_chords_cannot_be_bound_or_resolved() -> None:
    reg = ShortcutRegistry()
    expected_forbidden = [
        "Ctrl+K",
        "Ctrl+Space",
        "Alt+Space",
        "Alt+D",
        "F8",
        "F9",
        "Ctrl+Shift+Space",
        *(f"Ctrl+Alt+{d}" for d in range(10)),
    ]
    assert len(FORBIDDEN_CHORDS) == len(expected_forbidden)

    for spec in expected_forbidden:
        assert reg.is_forbidden(spec)
        assert reg.resolve(spec) is None
        with pytest.raises(ValueError, match="forbidden"):
            reg.register(spec, "illegal_action", 1, "Nope")


def test_collision_protection() -> None:
    reg = ShortcutRegistry()
    with pytest.raises(ValueError, match="already bound"):
        reg.register("Ctrl+L", "hijack_action", 1, "Conflict")


def test_passthrough_mode_suspends_all_except_escape_hatch() -> None:
    reg = ShortcutRegistry()
    assert reg.passthrough_enabled is False

    assert reg.toggle_passthrough() is True
    assert reg.resolve("Ctrl+L") is None
    assert reg.resolve("Ctrl+T") is None
    assert reg.resolve("Alt+O") is None
    assert reg.resolve("Alt+1") is None
    assert reg.resolve("Alt+R") is None
    assert reg.resolve("Esc") is None
    assert reg.resolve("Ctrl+Alt+R") is None
    assert reg.resolve("Ctrl+Alt+M") is None
    assert reg.resolve("Ctrl+Alt+I") is None
    assert reg.resolve("Ctrl+Alt+S") is None
    assert reg.resolve("Ctrl+Alt+K") is None
    assert reg.resolve("Alt+F8") is None
    assert reg.resolve("Ctrl+Alt+P") == "toggle_passthrough"

    assert reg.toggle_passthrough() is False
    assert reg.resolve("Ctrl+L") == "focus_url_bar"


def test_windows_altgr_guard() -> None:
    # AltGr producing '@' or '{' on EN/FR/EU keyboards arrives as Ctrl+Alt + printable text
    assert is_altgr_key_event(has_group_switch=False, has_ctrl=True, has_alt=True, text="@")
    assert is_altgr_key_event(has_group_switch=False, has_ctrl=True, has_alt=True, text="{")
    assert is_altgr_key_event(has_group_switch=True, has_ctrl=False, has_alt=False, text="")

    ctrl_alt = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
    assert qt_key_to_chord(ctrl_alt, int(Qt.Key.Key_2), "@") is None
    assert qt_key_to_chord(ctrl_alt, int(Qt.Key.Key_BracketLeft), "{") is None
    assert qt_key_to_chord(Qt.KeyboardModifier.GroupSwitchModifier, int(Qt.Key.Key_E), "€") is None

    # Genuine Ctrl+Alt+P has empty or control-character text ('\x10'), so it MUST resolve
    chord_empty = qt_key_to_chord(ctrl_alt, int(Qt.Key.Key_P), "")
    chord_ctrl_char = qt_key_to_chord(ctrl_alt, int(Qt.Key.Key_P), "\x10")
    assert chord_empty == KeyChord.parse("Ctrl+Alt+P")
    assert chord_ctrl_char == KeyChord.parse("Ctrl+Alt+P")

    # Backtab normalizes to Ctrl+Shift+Tab
    ctrl_shift = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    assert qt_key_to_chord(ctrl_shift, int(Qt.Key.Key_Backtab), "") == KeyChord.parse(
        "Ctrl+Shift+Tab"
    )


def test_readme_shortcuts_synchronized() -> None:
    readme_text = Path("README.md").read_text(encoding="utf-8")
    reg = ShortcutRegistry()
    # Every non-range discrete binding and action name should appear in README.md
    for binding in reg.list_bindings():
        assert binding.action in readme_text or binding.action.startswith(("jump_tab_", "switch_workspace_"))
    for token in (
        "Ctrl+L",
        "Ctrl+T",
        "Ctrl+W",
        "Ctrl+Shift+T",
        "Ctrl+R",
        "Alt+Left",
        "Alt+Right",
        "Ctrl+Tab",
        "Ctrl+Shift+Tab",
        "Alt+O",
        "Esc",
        "Alt+N",
        "Alt+R",
        "Alt+S",
        "Alt+H",
        "Ctrl+Alt+P",
        "Ctrl+Alt+R",
        "Ctrl+Alt+M",
        "Ctrl+Alt+I",
        "Ctrl+Alt+S",
        "Ctrl+Alt+K",
        "Alt+F8",
    ):
        assert token in readme_text
