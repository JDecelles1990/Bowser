"""Pure-Python contract and text normalization helpers for external TTS/STT integration."""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_TTS_MAX_CHARS = 8000
SPEAK_STDIN_FLAG = "--speak-stdin"

_HORIZONTAL_WS_RE = re.compile(r"[ \t\f\v]+")
_EXCESS_NEWLINES_RE = re.compile(r"\n{3,}")


@dataclass(frozen=True, slots=True)
class TtsLaunchConfig:
    """Launch configuration for the external TTS/STT desktop voice overlay."""

    executable_path: str
    script_path: str = ""
    max_chars: int = DEFAULT_TTS_MAX_CHARS


@dataclass(frozen=True, slots=True)
class TtsDispatchResult:
    """Result returned when Bowser dispatches speech text to TTS/STT."""

    ok: bool
    configured: bool
    message: str
    command: tuple[str, ...] = ()
    char_count: int = 0


def build_tts_command(config: TtsLaunchConfig) -> list[str]:
    """Build the argv command invoking external TTS/STT with `--speak-stdin`."""
    exe = (config.executable_path or "").strip()
    script = (config.script_path or "").strip()
    if not exe:
        raise ValueError("TTS/STT executable path cannot be empty.")
    if script:
        return [exe, script, SPEAK_STDIN_FLAG]
    if exe.lower().endswith(".exe"):
        return [exe, SPEAK_STDIN_FLAG]
    return [exe, SPEAK_STDIN_FLAG]


def prepare_speech_text(text: str, max_chars: int = DEFAULT_TTS_MAX_CHARS) -> str:
    """Normalize line breaks/whitespace and cap speech text cleanly at `max_chars`."""
    if not text or max_chars <= 0:
        return ""
    normalized = text.replace("\u2029", "\n").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_HORIZONTAL_WS_RE.sub(" ", line).strip() for line in normalized.split("\n")]
    joined = _EXCESS_NEWLINES_RE.sub("\n\n", "\n".join(lines)).strip()
    if not joined:
        return ""
    if len(joined) > max_chars:
        return joined[:max_chars].rstrip()
    return joined
