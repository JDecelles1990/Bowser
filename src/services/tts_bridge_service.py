"""Non-blocking launcher service for external TTS/STT via `--speak-stdin`."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from src.core.tts_bridge import (
    TtsDispatchResult,
    TtsLaunchConfig,
    build_tts_command,
    prepare_speech_text,
)
from src.services.settings_service import SettingsService

TtsLauncher = Callable[[list[str], bytes], None]

DEFAULT_TTS_SEARCH_ROOTS: tuple[Path, ...] = (Path(r"C:\Dev\TTS-STT"),)
DEFAULT_TTS_TEST_PHRASE = "Bowser connected to TTS/STT."


def detect_default_tts_config(
    *,
    search_roots: Sequence[Path] | None = None,
) -> TtsLaunchConfig | None:
    """Safely probe common TTS/STT install locations using `Path.is_file()` only."""
    roots = tuple(search_roots) if search_roots is not None else DEFAULT_TTS_SEARCH_ROOTS
    for root in roots:
        packaged_exe = root / "dist" / "TTS-STT" / "TTS-STT.exe"
        if packaged_exe.is_file():
            return TtsLaunchConfig(executable_path=str(packaged_exe), script_path="")

        main_py = root / "main.py"
        if not main_py.is_file():
            continue

        venv_pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
        if venv_pythonw.is_file():
            return TtsLaunchConfig(executable_path=str(venv_pythonw), script_path=str(main_py))

        venv_python = root / ".venv" / "Scripts" / "python.exe"
        if venv_python.is_file():
            return TtsLaunchConfig(executable_path=str(venv_python), script_path=str(main_py))

    return None


def _write_stdin_async(proc: subprocess.Popen[bytes], payload: bytes) -> None:
    def _writer() -> None:
        stream = proc.stdin
        if stream is None:
            return
        try:
            stream.write(payload)
            stream.flush()
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    thread = threading.Thread(target=_writer, name="bowser-tts-stdin", daemon=True)
    thread.start()


def _spawn_detached_tts(cmd: list[str], payload: bytes) -> None:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess,
        "CREATE_NEW_PROCESS_GROUP",
        0,
    )
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    _write_stdin_async(proc, payload)


class TtsBridgeService:
    """Dispatches normalized UTF-8 text to external TTS/STT without blocking Qt."""

    def __init__(
        self,
        settings_service: SettingsService,
        *,
        launcher: TtsLauncher | None = None,
        auto_detect: bool = True,
        search_roots: Sequence[Path] | None = None,
    ) -> None:
        self.settings_service = settings_service
        self._launcher: TtsLauncher = launcher or _spawn_detached_tts
        self._auto_detect = bool(auto_detect)
        self._search_roots = tuple(search_roots) if search_roots is not None else None

    def get_configured_paths(self) -> tuple[str, str]:
        return (
            self.settings_service.get_tts_executable_path(),
            self.settings_service.get_tts_script_path(),
        )

    def save_config(self, executable_path: str, script_path: str = "") -> TtsLaunchConfig:
        exe = self.settings_service.set_tts_executable_path(executable_path)
        script = self.settings_service.set_tts_script_path(script_path)
        return TtsLaunchConfig(executable_path=exe, script_path=script)

    def auto_detect_config(self) -> TtsLaunchConfig | None:
        return detect_default_tts_config(search_roots=self._search_roots)

    def get_effective_config(self) -> TtsLaunchConfig | None:
        exe, script = self.get_configured_paths()
        if exe:
            return TtsLaunchConfig(executable_path=exe, script_path=script)
        if self._auto_detect:
            return self.auto_detect_config()
        return None

    def speak_text(self, text: str) -> TtsDispatchResult:
        prepared = prepare_speech_text(text)
        if not prepared:
            return TtsDispatchResult(
                ok=False,
                configured=True,
                message="Highlight text first to read aloud.",
            )

        cfg = self.get_effective_config()
        if cfg is None or not cfg.executable_path.strip() or not Path(cfg.executable_path).is_file():
            return TtsDispatchResult(
                ok=False,
                configured=False,
                message="Configure TTS/STT path in Settings -> External Integrations (Ctrl+,)",
            )

        script = cfg.script_path.strip()
        if script and not Path(script).is_file():
            return TtsDispatchResult(
                ok=False,
                configured=False,
                message="Configure TTS/STT path in Settings -> External Integrations (Ctrl+,)",
            )

        try:
            cmd = build_tts_command(cfg)
            payload = prepared.encode("utf-8")
            self._launcher(cmd, payload)
        except (OSError, ValueError) as exc:
            return TtsDispatchResult(
                ok=False,
                configured=True,
                message=f"TTS/STT launch failed: {exc}",
            )

        return TtsDispatchResult(
            ok=True,
            configured=True,
            message="Sent to TTS/STT",
            command=tuple(cmd),
            char_count=len(prepared),
        )
