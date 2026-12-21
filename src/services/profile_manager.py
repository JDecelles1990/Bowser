"""Long-lived QWebEngineProfile owner enforcing Profile Lifetime & Mobile UA isolation."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.core.models import SideAppViewMode
from src.core.viewport import ViewportProtocol

MOBILE_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
)


class ProfileManager:
    """Owns all live QWebEngineProfile instances and guarantees safe shutdown ordering."""

    def __init__(
        self,
        profiles_root: Path,
        *,
        url_request_interceptor: Any | None = None,
        download_handler: Callable[[Any, str, bool], None] | None = None,
    ) -> None:
        self.profiles_root = Path(profiles_root)
        self._profiles: dict[str, Any] = {}
        self._active_viewports: set[ViewportProtocol] = set()
        # Keep a strong reference so Chromium IO-thread never sees a GC'd interceptor.
        self._url_request_interceptor: Any | None = url_request_interceptor
        self._download_handler: Callable[[Any, str, bool], None] | None = download_handler
        self._download_connections: list[tuple[Any, Any]] = []

    def set_download_handler(
        self,
        handler: Callable[[Any, str, bool], None] | None,
    ) -> None:
        """Register callback `(download_request, profile_key, is_ephemeral)` for all profiles."""
        self._download_handler = handler

    def _wire_download_signal(self, profile: Any, profile_key: str, is_ephemeral: bool) -> None:
        sig = getattr(profile, "downloadRequested", None)
        if sig is None:
            return

        def _on_download(req: Any, pk: str = profile_key, eph: bool = is_ephemeral) -> None:
            if self._download_handler is not None:
                self._download_handler(req, pk, eph)

        sig.connect(_on_download)
        self._download_connections.append((profile, _on_download))

    def register_viewport(self, viewport: ViewportProtocol) -> None:
        """Track an active viewport so shutdown disposes pages before profiles."""
        self._active_viewports.add(viewport)

    def unregister_viewport(self, viewport: ViewportProtocol) -> None:
        """Untrack a disposed viewport."""
        self._active_viewports.discard(viewport)

    @property
    def active_viewport_count(self) -> int:
        return len(self._active_viewports)

    @property
    def loaded_profile_keys(self) -> list[str]:
        return sorted(self._profiles.keys())

    def get_workspace_profile(self, profile_key: str, *, is_ephemeral: bool) -> Any:
        """Return a dedicated workspace QWebEngineProfile (never mutating its User-Agent)."""
        if profile_key in self._profiles:
            return self._profiles[profile_key]

        from PySide6.QtWebEngineCore import QWebEngineProfile

        if is_ephemeral:
            # Off-the-record profile with no persistent storage path.
            profile = QWebEngineProfile()
        else:
            storage_dir = self.profiles_root / profile_key
            storage_dir.mkdir(parents=True, exist_ok=True)
            profile = QWebEngineProfile(profile_key)
            profile.setPersistentStoragePath(str(storage_dir))
            profile.setCachePath(str(storage_dir / "cache"))
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies
            )

        if self._url_request_interceptor is not None:
            profile.setUrlRequestInterceptor(self._url_request_interceptor)
        self._wire_download_signal(profile, profile_key, is_ephemeral)

        self._profiles[profile_key] = profile
        return profile

    def get_side_app_profile(self, view_mode: SideAppViewMode) -> Any:
        """Return the isolated mobile or desktop Side-App profile."""
        key = f"side_app_{view_mode}"
        if key in self._profiles:
            return self._profiles[key]

        from PySide6.QtWebEngineCore import QWebEngineProfile

        storage_dir = self.profiles_root / key
        storage_dir.mkdir(parents=True, exist_ok=True)
        profile = QWebEngineProfile(key)
        profile.setPersistentStoragePath(str(storage_dir))
        profile.setCachePath(str(storage_dir / "cache"))
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies
        )
        if view_mode == "mobile":
            profile.setHttpUserAgent(MOBILE_USER_AGENT)
        if self._url_request_interceptor is not None:
            profile.setUrlRequestInterceptor(self._url_request_interceptor)
        self._wire_download_signal(profile, key, False)

        self._profiles[key] = profile
        return profile

    def shutdown(self) -> None:
        """Dispose all active viewports/pages BEFORE detaching interceptors and releasing profiles."""
        from PySide6.QtCore import QCoreApplication, QEvent

        for viewport in list(self._active_viewports):
            try:
                viewport.dispose()
            except Exception:
                pass
            self._active_viewports.discard(viewport)

        # Flush queued page.deleteLater() calls so every QWebEnginePage dies before its profile.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        for profile, slot in self._download_connections:
            try:
                profile.downloadRequested.disconnect(slot)
            except Exception:
                pass
        self._download_connections.clear()
        self._download_handler = None

        for profile in self._profiles.values():
            try:
                profile.setUrlRequestInterceptor(None)
            except Exception:
                pass

        self._profiles.clear()
        self._url_request_interceptor = None
