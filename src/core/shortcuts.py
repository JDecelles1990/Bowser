"""Pure-Python 3-tier keyboard shortcut registry with hands-off protection."""

from __future__ import annotations

from dataclasses import dataclass

_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift")
_MODIFIER_ALIASES = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
}
_KEY_ALIASES = {
    "esc": "Escape",
    "escape": "Escape",
    "space": "Space",
    "tab": "Tab",
    "backtab": "Tab",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
    "return": "Return",
    "enter": "Return",
    "pageup": "PageUp",
    "pgup": "PageUp",
    "pagedown": "PageDown",
    "pgdown": "PageDown",
    "plus": "+",
    "equal": "=",
    "minus": "-",
    "comma": ",",
}


def _normalize_key(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Shortcut key cannot be empty")
    lower = cleaned.lower()
    if lower in _KEY_ALIASES:
        return _KEY_ALIASES[lower]
    if len(cleaned) == 1:
        return cleaned.upper()
    if lower.startswith("f") and lower[1:].isdigit():
        return f"F{lower[1:]}"
    return cleaned[0].upper() + cleaned[1:]


@dataclass(frozen=True, slots=True)
class KeyChord:
    """Normalized modifier + key combination."""

    modifiers: frozenset[str]
    key: str

    def __post_init__(self) -> None:
        normalized_mods = frozenset(
            _MODIFIER_ALIASES[m.lower()] if m.lower() in _MODIFIER_ALIASES else m
            for m in self.modifiers
        )
        for mod in normalized_mods:
            if mod not in _MODIFIER_ORDER:
                raise ValueError(f"Unsupported modifier: {mod!r}")
        object.__setattr__(self, "modifiers", normalized_mods)
        object.__setattr__(self, "key", _normalize_key(self.key))

    @classmethod
    def parse(cls, spec: str) -> KeyChord:
        """Parse a human-readable chord specification such as 'Ctrl+Shift+T' or 'Ctrl++'."""
        cleaned = spec.strip()
        if not cleaned:
            raise ValueError(f"Invalid shortcut spec: {spec!r}")
        if cleaned == "+":
            return cls(modifiers=frozenset(), key="+")
        if cleaned.endswith("++"):
            prefix = cleaned[:-2]
            parts = [part.strip() for part in prefix.split("+") if part.strip()]
            key_token = "+"
        else:
            split_parts = [part.strip() for part in cleaned.split("+") if part.strip()]
            if not split_parts:
                raise ValueError(f"Invalid shortcut spec: {spec!r}")
            parts = split_parts[:-1]
            key_token = split_parts[-1]

        mods: list[str] = []
        for token in parts:
            canonical = _MODIFIER_ALIASES.get(token.lower())
            if canonical is None:
                raise ValueError(f"Unknown modifier {token!r} in {spec!r}")
            mods.append(canonical)
        return cls(modifiers=frozenset(mods), key=key_token)

    def display(self) -> str:
        """Format chord in canonical order (e.g. 'Ctrl+Shift+T')."""
        ordered = [m for m in _MODIFIER_ORDER if m in self.modifiers]
        key_label = "Esc" if self.key == "Escape" else self.key
        return "+".join([*ordered, key_label])


@dataclass(frozen=True, slots=True)
class ShortcutBinding:
    """Represents a registered keyboard shortcut action."""

    chord: KeyChord
    action: str
    tier: int
    description: str


# Explicit hands-off chords that Bowser must never bind or intercept.
FORBIDDEN_CHORDS: frozenset[KeyChord] = frozenset(
    {
        KeyChord.parse("Ctrl+K"),
        KeyChord.parse("Ctrl+Space"),
        KeyChord.parse("Alt+Space"),
        KeyChord.parse("F8"),
        KeyChord.parse("F9"),
        KeyChord.parse("Ctrl+Shift+Space"),
        *(KeyChord.parse(f"Ctrl+Alt+{digit}") for digit in range(10)),
    }
)

PASSTHROUGH_TOGGLE_CHORD = KeyChord.parse("Ctrl+Alt+P")
PASSTHROUGH_TOGGLE_ACTION = "toggle_passthrough"


class ShortcutRegistry:
    """Single source of truth for Bowser's 3-tier keyboard shortcuts."""

    def __init__(self, *, load_defaults: bool = True) -> None:
        self._bindings: dict[KeyChord, ShortcutBinding] = {}
        self._passthrough_enabled: bool = False
        if load_defaults:
            self._register_defaults()

    def _register_defaults(self) -> None:
        # Tier 1: Core Navigation, Tabs, Spotlight, Find, Zoom, Overview & Settings
        self.register("Ctrl+L", "focus_url_bar", 1, "Open Spotlight URL bar")
        self.register("Alt+D", "focus_url_bar", 1, "Focus URL bar (classic)")
        self.register("F6", "focus_url_bar", 1, "Focus URL bar (F6)")
        self.register("Ctrl+T", "new_tab", 1, "Duplicate current tab & focus URL bar")
        self.register("Ctrl+W", "close_tab", 1, "Close the active tab")
        self.register("Ctrl+F4", "close_tab", 1, "Close the active tab (classic)")
        self.register("Ctrl+Shift+T", "reopen_closed_tab", 1, "Reopen last closed tab")
        self.register("Ctrl+R", "reload_active_tab", 1, "Reload active tab")
        self.register("F5", "reload_active_tab", 1, "Reload active tab (F5)")
        self.register("Ctrl+Shift+R", "hard_reload_active_tab", 1, "Hard reload bypassing cache")
        self.register("Ctrl+F5", "hard_reload_active_tab", 1, "Hard reload bypassing cache (Ctrl+F5)")
        self.register("Alt+Left", "nav_back", 1, "Navigate back")
        self.register("Alt+Right", "nav_forward", 1, "Navigate forward")
        self.register("Ctrl+Tab", "next_tab", 1, "Cycle to next tab")
        self.register("Ctrl+PageDown", "next_tab", 1, "Cycle to next tab (Ctrl+PageDown)")
        self.register("Ctrl+Shift+Tab", "prev_tab", 1, "Cycle to previous tab")
        self.register("Ctrl+PageUp", "prev_tab", 1, "Cycle to previous tab (Ctrl+PageUp)")
        for idx in range(1, 9):
            self.register(f"Ctrl+{idx}", f"jump_tab_{idx}", 1, f"Jump to tab {idx}")
        self.register("Ctrl+9", "jump_tab_9", 1, "Jump to last tab")
        self.register("Ctrl+F", "open_find_bar", 1, "Find in page")
        self.register("F3", "find_next", 1, "Find next match")
        self.register("Shift+F3", "find_prev", 1, "Find previous match")
        self.register("Ctrl+=", "zoom_in", 1, "Zoom in")
        self.register("Ctrl++", "zoom_in", 1, "Zoom in (+)")
        self.register("Ctrl+-", "zoom_out", 1, "Zoom out")
        self.register("Ctrl+0", "reset_zoom", 1, "Reset zoom to 100%")
        self.register("Ctrl+D", "bookmark_current_page", 1, "Pin current page to workspace favorites")
        self.register("Ctrl+H", "toggle_web_memory", 1, "Open Web Memory / History drawer")
        self.register("Ctrl+J", "toggle_downloads", 1, "Toggle Downloads drawer")
        self.register("Alt+O", "toggle_overview", 1, "Toggle Workspaces & Tabs Overview")
        self.register("Ctrl+Shift+O", "toggle_overview", 1, "Toggle Workspaces & Tabs Overview")
        self.register("F11", "toggle_fullscreen", 1, "Toggle fullscreen mode")
        self.register("F12", "toggle_devtools", 1, "Toggle Developer Tools window")
        self.register("Ctrl+P", "print_to_pdf", 1, "Print active page to PDF in Downloads")
        self.register("Ctrl+,", "open_settings", 1, "Open Bowser Settings")
        self.register("Escape", "dismiss_overlay", 1, "Close Spotlight or return from Overview")

        # Tier 2: Workspaces, Side Pane, Split View & Ephemeral Tasks
        for idx in range(1, 10):
            self.register(
                f"Alt+{idx}",
                f"switch_workspace_{idx}",
                2,
                f"Switch to workspace {idx}",
            )
        self.register("Alt+N", "new_ephemeral_workspace", 2, "Create new ephemeral task workspace")
        self.register("Alt+R", "toggle_side_pane", 2, "Toggle Right Side-App Pane")
        self.register("Alt+S", "toggle_split_view", 2, "Toggle Split View")
        self.register("Alt+H", "hibernate_workspace", 2, "Hibernate active workspace")
        self.register("Alt+M", "toggle_mute_active_tab", 2, "Mute or unmute active tab")
        self.register("Alt+Shift+M", "mute_background_tabs", 2, "Mute all other open audible tabs")
        self.register(
            "Alt+B",
            "toggle_bubble_mode",
            2,
            "Collapse single-tab window to floating bubble",
        )
        self.register(
            "Alt+Shift+D",
            "detach_active_tab",
            2,
            "Detach active tab into a new window",
        )

        # Tier 3: Pass-Through Escape Hatch & Pass 2 Power-User Subsystems
        self.register("Ctrl+Alt+P", PASSTHROUGH_TOGGLE_ACTION, 3, "Toggle Pass-Through mode")
        self.register(
            "Ctrl+Alt+R",
            "toggle_read_only_shield",
            3,
            "Toggle Read-Only Shield for active domain",
        )
        self.register(
            "Ctrl+Alt+M",
            "toggle_web_memory",
            3,
            "Toggle Hybrid Web Memory Drawer",
        )
        self.register(
            "Ctrl+Alt+I",
            "toggle_ai_popover",
            3,
            "Toggle Local Ollama AI Popover (Selection-Aware)",
        )
        self.register(
            "Ctrl+Alt+G",
            "search_selection_google_side_panel",
            3,
            "Search highlighted text on Google in Right Side Panel",
        )
        self.register(
            "Ctrl+Alt+T",
            "read_selection_aloud",
            3,
            "Read highlighted text aloud in TTS/STT",
        )
        self.register(
            "Ctrl+Alt+E",
            "open_in_system_browser",
            3,
            "Open active URL in system default browser",
        )
        self.register(
            "Ctrl+Alt+S",
            "capture_sanitized_evidence",
            3,
            "Capture sanitized evidence screenshot",
        )
        self.register(
            "Ctrl+Alt+K",
            "toggle_command_palette",
            3,
            "Open Unified Command Palette",
        )
        self.register(
            "Alt+F8",
            "toggle_window_visibility",
            3,
            "Toggle Bowser window (Show / Minimize to Tray)",
        )

    @property
    def passthrough_enabled(self) -> bool:
        """Return True when pass-through mode is suspending Bowser shortcuts."""
        return self._passthrough_enabled

    def set_passthrough(self, enabled: bool) -> bool:
        """Explicitly set pass-through mode and return the new state."""
        self._passthrough_enabled = bool(enabled)
        return self._passthrough_enabled

    def toggle_passthrough(self) -> bool:
        """Toggle pass-through mode and return the new state."""
        self._passthrough_enabled = not self._passthrough_enabled
        return self._passthrough_enabled

    def is_forbidden(self, chord: KeyChord | str) -> bool:
        """Return True if the chord is in the protected hands-off set."""
        parsed = KeyChord.parse(chord) if isinstance(chord, str) else chord
        return parsed in FORBIDDEN_CHORDS

    def register(
        self,
        chord: KeyChord | str,
        action: str,
        tier: int,
        description: str = "",
    ) -> ShortcutBinding:
        """Register a shortcut chord while enforcing hands-off and collision rules."""
        parsed = KeyChord.parse(chord) if isinstance(chord, str) else chord
        if parsed in FORBIDDEN_CHORDS:
            raise ValueError(f"Chord {parsed.display()} is reserved/forbidden and cannot be bound.")
        existing = self._bindings.get(parsed)
        if existing is not None and existing.action != action:
            raise ValueError(
                f"Chord {parsed.display()} already bound to {existing.action!r}; "
                f"cannot rebind to {action!r}."
            )
        binding = ShortcutBinding(chord=parsed, action=action, tier=tier, description=description)
        self._bindings[parsed] = binding
        return binding

    def resolve(self, chord: KeyChord | str) -> str | None:
        """Resolve a chord to an action name, honoring forbidden and pass-through rules."""
        parsed = KeyChord.parse(chord) if isinstance(chord, str) else chord
        if parsed in FORBIDDEN_CHORDS:
            return None
        if self._passthrough_enabled:
            if parsed == PASSTHROUGH_TOGGLE_CHORD:
                return PASSTHROUGH_TOGGLE_ACTION
            return None
        binding = self._bindings.get(parsed)
        return binding.action if binding is not None else None

    def list_bindings(self) -> list[ShortcutBinding]:
        """Return all registered bindings sorted by tier then display name."""
        return sorted(self._bindings.values(), key=lambda b: (b.tier, b.chord.display()))
