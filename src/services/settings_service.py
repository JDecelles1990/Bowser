"""Qt-free application settings service and Chromium GPU flag builder."""

from __future__ import annotations

import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

from src.core.permissions import ALL_PERMISSION_TYPES, DefaultPermissionPolicy, PermissionType
from src.repositories.settings_repo import SettingsRepository

VALID_GRAPHICS_APIS = ("auto", "d3d11", "opengl", "software")
DEFAULT_OLLAMA_ENDPOINT = "http://127.0.0.1:11434"

KEY_HW_ACCEL = "perf.hardware_acceleration"
KEY_GPU_RASTER = "perf.gpu_rasterization"
KEY_SMOOTH_SCROLL = "perf.smooth_scrolling"
KEY_GRAPHICS_API = "perf.graphics_api"
KEY_OLLAMA_ENDPOINT = "ai.ollama_endpoint"
KEY_DOWNLOADS_DIR = "downloads_dir"
KEY_AUTOSCROLL_ENABLED = "autoscroll.enabled"
KEY_AUTOSCROLL_MAX_SPEED = "autoscroll.max_speed"
KEY_SELECTION_QUICK_PILL = "selection_quick_pill_enabled"
KEY_WINDOW_OPACITY = "window.opacity_percent"
KEY_ADBLOCK_ENABLED = "adblock.enabled"
KEY_TTS_EXECUTABLE_PATH = "tts_executable_path"
KEY_TTS_SCRIPT_PATH = "tts_script_path"


def default_downloads_dir() -> Path:
    """Return the user's default Downloads folder."""
    return (Path.home() / "Downloads").resolve()


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    lowered = raw.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    return default


def _bool_str(val: bool) -> str:
    return "true" if val else "false"


@dataclass(frozen=True, slots=True)
class PerformanceSettings:
    """Persisted GPU and scrolling performance preferences."""

    hardware_acceleration: bool = True
    gpu_rasterization: bool = True
    smooth_scrolling: bool = True
    graphics_api: str = "auto"


def build_chromium_flags(
    perf: PerformanceSettings,
    *,
    existing_flags: str = "",
    force_gpu: bool = False,
    force_no_gpu: bool = False,
    platform: str | None = None,
) -> str:
    """Merge user QTWEBENGINE_CHROMIUM_FLAGS with Bowser's performance settings."""
    plat = platform if platform is not None else sys.platform
    try:
        tokens = shlex.split(existing_flags, posix=True) if existing_flags.strip() else []
    except ValueError:
        tokens = existing_flags.split()

    if force_no_gpu:
        gpu_enabled = False
    elif force_gpu:
        gpu_enabled = True
    else:
        gpu_enabled = perf.hardware_acceleration

    managed_gpu_flags = {
        "--disable-gpu",
        "--enable-gpu-rasterization",
        "--ignore-gpu-blocklist",
        "--enable-zero-copy",
    }
    out: list[str] = []
    for tok in tokens:
        if gpu_enabled and tok == "--disable-gpu":
            continue
        if not gpu_enabled and tok in managed_gpu_flags and tok != "--disable-gpu":
            continue
        if tok not in out:
            out.append(tok)

    def _add(flag: str) -> None:
        if flag not in out:
            out.append(flag)

    if gpu_enabled:
        has_angle = any(tok.startswith("--use-angle=") for tok in out)
        if not has_angle:
            if perf.graphics_api == "d3d11":
                _add("--use-angle=d3d11")
            elif perf.graphics_api == "opengl" or (
                plat == "win32" and perf.graphics_api == "auto"
            ):
                _add("--use-angle=gl")
                if plat == "win32":
                    _add("--disable-gpu-compositing")
        _add("--ignore-gpu-blocklist")
        if perf.gpu_rasterization:
            _add("--enable-gpu-rasterization")
            if "--disable-gpu-compositing" not in out:
                _add("--enable-zero-copy")
    else:
        _add("--disable-gpu")

    if perf.smooth_scrolling:
        _add("--enable-smooth-scrolling")

    return " ".join(out)


class SettingsService:
    """Typed facade over `SettingsRepository` for performance, permissions, and AI settings."""

    def __init__(self, repo: SettingsRepository) -> None:
        self.repo = repo

    def get_performance(self) -> PerformanceSettings:
        data = self.repo.get_all()
        api = (data.get(KEY_GRAPHICS_API) or "auto").strip().lower()
        if api not in VALID_GRAPHICS_APIS:
            api = "auto"
        return PerformanceSettings(
            hardware_acceleration=_parse_bool(data.get(KEY_HW_ACCEL), True),
            gpu_rasterization=_parse_bool(data.get(KEY_GPU_RASTER), True),
            smooth_scrolling=_parse_bool(data.get(KEY_SMOOTH_SCROLL), True),
            graphics_api=api,
        )

    def save_performance(self, perf: PerformanceSettings) -> PerformanceSettings:
        api = perf.graphics_api.strip().lower()
        if api not in VALID_GRAPHICS_APIS:
            api = "auto"
        normalized = PerformanceSettings(
            hardware_acceleration=bool(perf.hardware_acceleration),
            gpu_rasterization=bool(perf.gpu_rasterization),
            smooth_scrolling=bool(perf.smooth_scrolling),
            graphics_api=api,
        )
        self.repo.set_many(
            {
                KEY_HW_ACCEL: _bool_str(normalized.hardware_acceleration),
                KEY_GPU_RASTER: _bool_str(normalized.gpu_rasterization),
                KEY_SMOOTH_SCROLL: _bool_str(normalized.smooth_scrolling),
                KEY_GRAPHICS_API: normalized.graphics_api,
            }
        )
        return normalized

    def get_permission_default(self, permission_type: PermissionType) -> DefaultPermissionPolicy:
        raw = self.repo.get(f"perm.default.{permission_type}")
        if raw in ("ask", "allow", "deny"):
            return raw  # type: ignore[return-value]
        return "ask"

    def set_permission_default(
        self,
        permission_type: PermissionType,
        policy: DefaultPermissionPolicy,
    ) -> None:
        if policy not in ("ask", "allow", "deny"):
            raise ValueError(f"Unsupported permission default policy: {policy!r}")
        self.repo.set(f"perm.default.{permission_type}", policy)

    def get_all_permission_defaults(self) -> dict[PermissionType, DefaultPermissionPolicy]:
        return {ptype: self.get_permission_default(ptype) for ptype in ALL_PERMISSION_TYPES}

    def get_ollama_endpoint(self) -> str:
        raw = (self.repo.get(KEY_OLLAMA_ENDPOINT) or "").strip().rstrip("/")
        return raw or DEFAULT_OLLAMA_ENDPOINT

    def set_ollama_endpoint(self, endpoint: str) -> str:
        cleaned = endpoint.strip().rstrip("/") or DEFAULT_OLLAMA_ENDPOINT
        self.repo.set(KEY_OLLAMA_ENDPOINT, cleaned)
        return cleaned

    def get_downloads_dir(self) -> Path:
        raw = (self.repo.get(KEY_DOWNLOADS_DIR) or "").strip()
        return Path(raw).expanduser().resolve() if raw else default_downloads_dir()

    def set_downloads_dir(self, path: str | Path) -> Path:
        cleaned = str(path).strip()
        resolved = Path(cleaned).expanduser().resolve() if cleaned else default_downloads_dir()
        self.repo.set(KEY_DOWNLOADS_DIR, str(resolved))
        return resolved

    def get_autoscroll_enabled(self) -> bool:
        return _parse_bool(self.repo.get(KEY_AUTOSCROLL_ENABLED), True)

    def set_autoscroll_enabled(self, enabled: bool) -> bool:
        val = bool(enabled)
        self.repo.set(KEY_AUTOSCROLL_ENABLED, _bool_str(val))
        return val

    def get_autoscroll_max_speed(self) -> float:
        raw = self.repo.get(KEY_AUTOSCROLL_MAX_SPEED)
        try:
            speed = float(raw) if raw is not None else 1400.0
        except ValueError:
            speed = 1400.0
        return max(200.0, min(4000.0, speed))

    def set_autoscroll_max_speed(self, max_speed: float) -> float:
        clamped = max(200.0, min(4000.0, float(max_speed)))
        self.repo.set(KEY_AUTOSCROLL_MAX_SPEED, f"{clamped:.0f}")
        return clamped

    def get_selection_quick_pill_enabled(self) -> bool:
        return _parse_bool(self.repo.get(KEY_SELECTION_QUICK_PILL), True)

    def set_selection_quick_pill_enabled(self, enabled: bool) -> bool:
        val = bool(enabled)
        self.repo.set(KEY_SELECTION_QUICK_PILL, _bool_str(val))
        return val

    def get_window_opacity_percent(self) -> int:
        raw = self.repo.get(KEY_WINDOW_OPACITY)
        try:
            pct = int(round(float(raw))) if raw is not None else 100
        except ValueError:
            pct = 100
        return max(50, min(100, pct))

    def set_window_opacity_percent(self, percent: int) -> int:
        clamped = max(50, min(100, int(percent)))
        self.repo.set(KEY_WINDOW_OPACITY, str(clamped))
        return clamped

    def get_adblock_enabled(self) -> bool:
        return _parse_bool(self.repo.get(KEY_ADBLOCK_ENABLED), True)

    def set_adblock_enabled(self, enabled: bool) -> bool:
        val = bool(enabled)
        self.repo.set(KEY_ADBLOCK_ENABLED, _bool_str(val))
        return val

    def get_tts_executable_path(self) -> str:
        return (self.repo.get(KEY_TTS_EXECUTABLE_PATH) or "").strip()

    def set_tts_executable_path(self, path: str) -> str:
        cleaned = (path or "").strip()
        self.repo.set(KEY_TTS_EXECUTABLE_PATH, cleaned)
        return cleaned

    def get_tts_script_path(self) -> str:
        return (self.repo.get(KEY_TTS_SCRIPT_PATH) or "").strip()

    def set_tts_script_path(self, path: str) -> str:
        cleaned = (path or "").strip()
        self.repo.set(KEY_TTS_SCRIPT_PATH, cleaned)
        return cleaned
