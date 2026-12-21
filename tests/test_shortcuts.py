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
    assert reg.resolve("Alt+D") == "focus_url_bar"
    assert reg.resolve("F6") == "focus_url_bar"
    assert reg.resolve("Ctrl+T") == "new_tab"
    assert reg.resolve("Ctrl+W") == "close_tab"
    assert reg.resolve("Ctrl+F4") == "close_tab"
    assert reg.resolve("Ctrl+Shift+T") == "reopen_closed_tab"
    assert reg.resolve("Ctrl+R") == "reload_active_tab"
    assert reg.resolve("F5") == "reload_active_tab"
    assert reg.resolve("Ctrl+Shift+R") == "hard_reload_active_tab"
    assert reg.resolve("Ctrl+F5") == "hard_reload_active_tab"
    assert reg.resolve("Alt+Left") == "nav_back"
    assert reg.resolve("Alt+Right") == "nav_forward"
    assert reg.resolve("Ctrl+Tab") == "next_tab"
    assert reg.resolve("Ctrl+PageDown") == "next_tab"
    assert reg.resolve("Ctrl+Shift+Tab") == "prev_tab"
    assert reg.resolve("Ctrl+PageUp") == "prev_tab"
    for idx in range(1, 10):
        assert reg.resolve(f"Ctrl+{idx}") == f"jump_tab_{idx}"
    assert reg.resolve("Ctrl+F") == "open_find_bar"
    assert reg.resolve("F3") == "find_next"
    assert reg.resolve("Shift+F3") == "find_prev"
    assert reg.resolve("Ctrl+=") == "zoom_in"
    assert reg.resolve("Ctrl++") == "zoom_in"
    assert reg.resolve("Ctrl+-") == "zoom_out"
    assert reg.resolve("Ctrl+0") == "reset_zoom"
    assert reg.resolve("Ctrl+D") == "bookmark_current_page"
    assert reg.resolve("Ctrl+H") == "toggle_web_memory"
    assert reg.resolve("Ctrl+J") == "toggle_downloads"
    assert reg.resolve("Alt+O") == "toggle_overview"
    assert reg.resolve("Ctrl+Shift+O") == "toggle_overview"
    assert reg.resolve("F11") == "toggle_fullscreen"
    assert reg.resolve("F12") == "toggle_devtools"
    assert reg.resolve("Ctrl+P") == "print_to_pdf"
    assert reg.resolve("Ctrl+,") == "open_settings"
    assert reg.resolve("Esc") == "dismiss_overlay"

    # Tier 2 (includes Alt+R = side pane, Alt+S = split view adjustment)
    for idx in range(1, 10):
        assert reg.resolve(f"Alt+{idx}") == f"switch_workspace_{idx}"
    assert reg.resolve("Alt+N") == "new_ephemeral_workspace"
    assert reg.resolve("Alt+R") == "toggle_side_pane"
    assert reg.resolve("Alt+S") == "toggle_split_view"
    assert reg.resolve("Alt+H") == "hibernate_workspace"
    assert reg.resolve("Alt+M") == "toggle_mute_active_tab"
    assert reg.resolve("Alt+Shift+M") == "mute_background_tabs"
    assert reg.resolve("Alt+B") == "toggle_bubble_mode"
    assert reg.resolve("Alt+Shift+D") == "detach_active_tab"

    # Tier 3
    assert reg.resolve("Ctrl+Alt+P") == "toggle_passthrough"
    assert reg.resolve("Ctrl+Alt+R") == "toggle_read_only_shield"
    assert reg.resolve("Ctrl+Alt+M") == "toggle_web_memory"
    assert reg.resolve("Ctrl+Alt+I") == "toggle_ai_popover"
    assert reg.resolve("Ctrl+Alt+G") == "search_selection_google_side_panel"
    assert reg.resolve("Ctrl+Alt+T") == "read_selection_aloud"
    assert reg.resolve("Ctrl+Alt+E") == "open_in_system_browser"
    assert reg.resolve("Ctrl+Alt+S") == "capture_sanitized_evidence"
    assert reg.resolve("Ctrl+Alt+K") == "toggle_command_palette"
    assert reg.resolve("Alt+F8") == "toggle_window_visibility"


def test_forbidden_chords_cannot_be_bound_or_resolved() -> None:
    reg = ShortcutRegistry()
    expected_forbidden = [
        "Ctrl+K",
        "Ctrl+Space",
        "Alt+Space",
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
    assert reg.resolve("Ctrl+Alt+G") is None
    assert reg.resolve("Ctrl+Alt+T") is None
    assert reg.resolve("Ctrl+Alt+E") is None
    assert reg.resolve("F12") is None
    assert reg.resolve("Ctrl+P") is None
    assert reg.resolve("Alt+M") is None
    assert reg.resolve("Alt+Shift+M") is None
    assert reg.resolve("Alt+B") is None
    assert reg.resolve("Alt+Shift+D") is None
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

    # Classic navigation, zoom, find, and settings keys convert cleanly
    ctrl = Qt.KeyboardModifier.ControlModifier
    alt = Qt.KeyboardModifier.AltModifier
    assert qt_key_to_chord(ctrl, int(Qt.Key.Key_PageUp), "") == KeyChord.parse("Ctrl+PageUp")
    assert qt_key_to_chord(ctrl, int(Qt.Key.Key_PageDown), "") == KeyChord.parse("Ctrl+PageDown")
    assert qt_key_to_chord(alt, int(Qt.Key.Key_D), "") == KeyChord.parse("Alt+D")
    assert qt_key_to_chord(Qt.KeyboardModifier.NoModifier, int(Qt.Key.Key_F5), "") == KeyChord.parse("F5")
    assert qt_key_to_chord(ctrl_shift, int(Qt.Key.Key_Plus), "+") == KeyChord.parse("Ctrl++")
    assert qt_key_to_chord(ctrl, int(Qt.Key.Key_Equal), "=") == KeyChord.parse("Ctrl+=")
    assert qt_key_to_chord(ctrl, int(Qt.Key.Key_Minus), "-") == KeyChord.parse("Ctrl+-")
    assert qt_key_to_chord(ctrl, int(Qt.Key.Key_Comma), ",") == KeyChord.parse("Ctrl+,")


def test_readme_shortcuts_synchronized() -> None:
    readme_text = Path("README.md").read_text(encoding="utf-8")
    reg = ShortcutRegistry()
    # Every non-range discrete binding and action name should appear in README.md
    for binding in reg.list_bindings():
        assert binding.action in readme_text or binding.action.startswith(("jump_tab_", "switch_workspace_"))
    for token in (
        "Ctrl+L",
        "Alt+D",
        "F6",
        "Ctrl+T",
        "Ctrl+W",
        "Ctrl+F4",
        "Ctrl+Shift+T",
        "Ctrl+R",
        "F5",
        "Ctrl+Shift+R",
        "Ctrl+F5",
        "Alt+Left",
        "Alt+Right",
        "Ctrl+Tab",
        "Ctrl+PageDown",
        "Ctrl+Shift+Tab",
        "Ctrl+PageUp",
        "Ctrl+F",
        "F3",
        "Shift+F3",
        "Ctrl+=",
        "Ctrl++",
        "Ctrl+-",
        "Ctrl+0",
        "Ctrl+D",
        "Ctrl+H",
        "Ctrl+J",
        "Alt+O",
        "Ctrl+Shift+O",
        "F11",
        "F12",
        "Ctrl+P",
        "Ctrl+,",
        "Esc",
        "Alt+N",
        "Alt+R",
        "Alt+S",
        "Alt+H",
        "Alt+M",
        "Alt+Shift+M",
        "Alt+B",
        "Alt+Shift+D",
        "Ctrl+Alt+P",
        "Ctrl+Alt+R",
        "Ctrl+Alt+M",
        "Ctrl+Alt+I",
        "Ctrl+Alt+G",
        "Ctrl+Alt+T",
        "Ctrl+Alt+E",
        "Ctrl+Alt+S",
        "Ctrl+Alt+K",
        "Alt+F8",
    ):
        assert token in readme_text
