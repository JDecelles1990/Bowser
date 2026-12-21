"""Pure-Python origin normalization and site permission policy helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

PermissionType = Literal[
    "microphone",
    "camera",
    "mic_and_camera",
    "notifications",
    "geolocation",
    "clipboard",
]
PermissionDecision = Literal["allow", "deny"]
DefaultPermissionPolicy = Literal["ask", "allow", "deny"]
EffectivePermission = Literal["allow", "deny", "ask"]

ALL_PERMISSION_TYPES: tuple[PermissionType, ...] = (
    "microphone",
    "camera",
    "mic_and_camera",
    "notifications",
    "geolocation",
    "clipboard",
)

PERMISSION_LABELS: dict[PermissionType, str] = {
    "microphone": "Microphone",
    "camera": "Camera",
    "mic_and_camera": "Microphone & Camera",
    "notifications": "Notifications",
    "geolocation": "Location",
    "clipboard": "Clipboard",
}

PERMISSION_EMOJIS: dict[PermissionType, str] = {
    "microphone": "🎙️",
    "camera": "📷",
    "mic_and_camera": "🎙️📷",
    "notifications": "🔔",
    "geolocation": "📍",
    "clipboard": "📋",
}


@dataclass(frozen=True, slots=True)
class SitePermissionRule:
    """Persisted per-origin site permission decision."""

    id: int
    origin: str
    permission_type: PermissionType
    decision: PermissionDecision
    updated_at: str


def normalize_origin(url: str) -> str:
    """Normalize a URL into canonical `scheme://host[:port]` (or `''` for non-origin URLs)."""
    text = (url or "").strip()
    if not text:
        return ""
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""

    scheme = parsed.scheme.lower()
    if scheme == "file":
        return "file://"
    if scheme not in ("http", "https"):
        return ""

    host = (parsed.hostname or "").strip().rstrip(".").lower()
    if not host:
        return ""

    port = parsed.port
    default_port = 80 if scheme == "http" else 443
    if port is not None and port != default_port:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def resolve_permission(
    origin: str,
    permission_type: PermissionType,  # noqa: ARG001
    *,
    saved_decision: PermissionDecision | None,
    default_policy: DefaultPermissionPolicy = "ask",
) -> EffectivePermission:
    """Resolve effective permission given an origin, saved rule, and default policy."""
    if not origin:
        return "deny"
    if saved_decision in ("allow", "deny"):
        return saved_decision
    if default_policy in ("allow", "deny", "ask"):
        return default_policy
    return "ask"
