"""Pure-Python custom `bowser://` URI parser and single-instance IPC payload codec."""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import parse_qs, quote_plus, urlsplit

ALLOWED_TARGET_SCHEMES: frozenset[str] = frozenset({"http", "https", "about", "file"})


@dataclass(frozen=True, slots=True)
class OpenUrlRequest:
    """Validated inbound navigation request from CLI or `bowser://` URI."""

    url: str
    workspace: str | None = None
    ephemeral: bool = False


def is_safe_external_url(url: str) -> bool:
    """Return True strictly for http/https URLs with a non-empty hostname."""
    cleaned = (url or "").strip()
    if not cleaned:
        return False
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool((parsed.hostname or "").strip())


def build_google_search_url(query: str, max_chars: int = 500) -> str:
    """Normalize, truncate, and encode a highlighted text query into a Google Search URL."""
    collapsed = " ".join((query or "").replace("\u2029", " ").split())
    if max_chars > 0 and len(collapsed) > max_chars:
        collapsed = collapsed[:max_chars].strip()
    if not collapsed:
        raise ValueError("Search query cannot be empty")
    return f"https://www.google.com/search?q={quote_plus(collapsed)}"


def validate_target_url(raw_url: str) -> str:
    """Ensure inbound target URL uses an allowed safe scheme."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise ValueError("Target URL cannot be empty")
    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if not scheme:
        # Bare hostnames like example.com normalize safely via https://
        return f"https://{cleaned}"
    if scheme not in ALLOWED_TARGET_SCHEMES:
        raise ValueError(f"Unsupported target URL scheme: {scheme!r}")
    return cleaned


def _parse_bool_flag(raw: str | None) -> bool:
    if raw is None or not raw.strip():
        return False
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean flag value: {raw!r}")


def parse_bowser_uri(raw_uri: str) -> OpenUrlRequest:
    """Parse `bowser://open?workspace=<name>&url=<encoded>&ephemeral=0|1`."""
    text = (raw_uri or "").strip()
    if not text:
        raise ValueError("URI cannot be empty")

    parsed = urlsplit(text)
    if parsed.scheme.lower() != "bowser":
        raise ValueError(f"Expected 'bowser://' URI scheme, got {parsed.scheme!r}")

    action = (parsed.netloc or parsed.path.lstrip("/")).strip("/").lower()
    if action != "open":
        raise ValueError(f"Unsupported bowser:// action: {action!r}")

    params = parse_qs(parsed.query, keep_blank_values=False)
    url_vals = params.get("url")
    if not url_vals or not url_vals[0].strip():
        raise ValueError("Missing required 'url' query parameter in bowser:// URI")

    target_url = validate_target_url(url_vals[0])
    ws_vals = params.get("workspace")
    workspace = ws_vals[0].strip() if ws_vals and ws_vals[0].strip() else None
    ephemeral = _parse_bool_flag(params.get("ephemeral", [None])[0])

    return OpenUrlRequest(url=target_url, workspace=workspace, ephemeral=ephemeral)


def serialize_ipc_request(request: OpenUrlRequest) -> bytes:
    """Serialize an `OpenUrlRequest` into newline-delimited UTF-8 JSON bytes."""
    payload = {
        "url": validate_target_url(request.url),
        "workspace": request.workspace,
        "ephemeral": bool(request.ephemeral),
    }
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


def deserialize_ipc_request(raw_bytes: bytes) -> OpenUrlRequest:
    """Deserialize and validate an IPC `OpenUrlRequest` payload."""
    text = raw_bytes.decode("utf-8").strip()
    if not text:
        raise ValueError("Empty IPC payload")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("IPC payload must be a JSON object")
    url = validate_target_url(str(data.get("url") or ""))
    raw_ws = data.get("workspace")
    workspace = str(raw_ws).strip() if isinstance(raw_ws, str) and raw_ws.strip() else None
    ephemeral = bool(data.get("ephemeral", False))
    return OpenUrlRequest(url=url, workspace=workspace, ephemeral=ephemeral)
