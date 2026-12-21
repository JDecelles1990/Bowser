"""Pure-Python thread-safe Read-Only Shield policy and tracking parameter scrubber."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SAFE_HTTP_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})
TRACKING_PARAM_EXACT: frozenset[str] = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})
TRACKING_PARAM_PREFIX = "utm_"

ShieldAction = Literal["allow", "block", "redirect"]


def normalize_hostname(host: str) -> str:
    """Normalize a hostname or host:port string to lowercase without trailing dot."""
    cleaned = (host or "").strip().rstrip(".").lower()
    if not cleaned:
        return ""
    if cleaned.startswith("[") and "]" in cleaned:
        return cleaned[1 : cleaned.index("]")]
    if ":" in cleaned:
        return cleaned.split(":", 1)[0]
    return cleaned


def hostname_matches(hostname: str, pattern: str) -> bool:
    """Return True if normalized `hostname` matches exact or wildcard `*.domain.com` pattern."""
    host = normalize_hostname(hostname)
    pat = normalize_hostname(pattern)
    if not host or not pat:
        return False
    if pat == "*":
        return True
    if pat.startswith("*."):
        suffix = pat[2:]
        if not suffix:
            return False
        return host.endswith(f".{suffix}") and len(host) > len(suffix) + 1
    return host == pat


def domain_in_set(hostname: str, domains: frozenset[str]) -> bool:
    """Return True if `hostname` or any parent suffix exists in `domains` (O(labels))."""
    host = normalize_hostname(hostname)
    if not host or not domains:
        return False
    current = host
    while current:
        if current in domains:
            return True
        dot = current.find(".")
        if dot < 0:
            break
        current = current[dot + 1 :]
    return False


def scrub_tracking_params(url: str) -> str:
    """Strip common tracking query parameters (`utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`).

    Returns the original string verbatim when no tracking parameters are present so callers
    can safely test ``scrubbed != url`` without triggering redirect loops.
    """
    text = (url or "").strip()
    if not text:
        return text
    try:
        parsed = urlsplit(text)
    except ValueError:
        return text

    if parsed.scheme.lower() not in ("http", "https") or not parsed.query:
        return text

    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    kept: list[tuple[str, str]] = []
    removed = False
    for key, value in pairs:
        lower_key = key.lower()
        if lower_key.startswith(TRACKING_PARAM_PREFIX) or lower_key in TRACKING_PARAM_EXACT:
            removed = True
        else:
            kept.append((key, value))

    if not removed:
        return text

    new_query = urlencode(kept, doseq=True)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment))


@dataclass(frozen=True, slots=True)
class ShieldSnapshot:
    """Immutable policy snapshot consumed lock-free by request evaluation."""

    shielded_patterns: tuple[str, ...] = ()
    oauth_allowlist: tuple[tuple[str, str], ...] = ()
    adblock_enabled: bool = True
    adblock_domains: frozenset[str] = frozenset()
    adblock_bypasses: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class ShieldDecision:
    """Result of evaluating an HTTP request against ShieldPolicy."""

    action: ShieldAction
    reason: str
    hostname: str
    method: str
    url: str
    scrubbed_url: str | None = None
    used_override: bool = False


class ShieldPolicy:
    """Thread-safe Read-Only Shield policy engine with immutable snapshot swaps."""

    def __init__(self, snapshot: ShieldSnapshot | None = None) -> None:
        self._lock = threading.RLock()
        self._snapshot: ShieldSnapshot = snapshot or ShieldSnapshot()
        self._one_shot_overrides: dict[str, int] = {}

    def snapshot(self) -> ShieldSnapshot:
        """Return the current immutable policy snapshot."""
        with self._lock:
            return self._snapshot

    def replace_snapshot(self, snapshot: ShieldSnapshot) -> None:
        """Atomically replace the active policy snapshot."""
        with self._lock:
            self._snapshot = snapshot

    def grant_one_shot_override(self, hostname: str, count: int = 1) -> None:
        """Grant `count` temporary mutating-request overrides for `hostname`."""
        host = normalize_hostname(hostname)
        if not host or count <= 0:
            return
        with self._lock:
            self._one_shot_overrides[host] = self._one_shot_overrides.get(host, 0) + count

    def clear_overrides(self, hostname: str | None = None) -> None:
        """Clear 1-shot overrides for a specific host or all hosts."""
        with self._lock:
            if hostname is None:
                self._one_shot_overrides.clear()
            else:
                self._one_shot_overrides.pop(normalize_hostname(hostname), None)

    def remaining_overrides(self, hostname: str) -> int:
        """Return remaining 1-shot overrides for `hostname`."""
        host = normalize_hostname(hostname)
        with self._lock:
            return self._one_shot_overrides.get(host, 0)

    def is_hostname_shielded(self, hostname: str) -> bool:
        """Return True if `hostname` matches any shielded domain pattern."""
        host = normalize_hostname(hostname)
        if not host:
            return False
        with self._lock:
            snap = self._snapshot
        return any(hostname_matches(host, pat) for pat in snap.shielded_patterns)

    def is_adblock_enabled(self) -> bool:
        """Return True when global built-in ad-blocking is enabled."""
        with self._lock:
            return self._snapshot.adblock_enabled

    def is_adblock_bypassed(self, hostname: str) -> bool:
        """Return True if `hostname` (or parent domain) is paused in ad-block bypasses."""
        host = normalize_hostname(hostname)
        if not host:
            return False
        with self._lock:
            snap = self._snapshot
        return domain_in_set(host, snap.adblock_bypasses)

    def evaluate(
        self,
        url: str,
        method: str,
        *,
        is_main_frame: bool = True,
        first_party_host: str = "",
    ) -> ShieldDecision:
        """Evaluate an HTTP request for tracking scrub, ad-block, and Read-Only blocking."""
        upper_method = (method or "GET").strip().upper() or "GET"
        try:
            parsed = urlsplit(url)
            scheme = parsed.scheme.lower()
            hostname = normalize_hostname(parsed.hostname or "")
            path = parsed.path or "/"
        except ValueError:
            return ShieldDecision("allow", "invalid_url", "", upper_method, url)

        if is_main_frame and upper_method == "GET" and scheme in ("http", "https"):
            scrubbed = scrub_tracking_params(url)
            if scrubbed != url:
                return ShieldDecision(
                    action="redirect",
                    reason="tracking_scrub",
                    hostname=hostname,
                    method=upper_method,
                    url=url,
                    scrubbed_url=scrubbed,
                )

        if not is_main_frame and scheme in ("http", "https") and hostname:
            with self._lock:
                snap_ab = self._snapshot
            if snap_ab.adblock_enabled and snap_ab.adblock_domains:
                fp_host = normalize_hostname(first_party_host)
                if not (fp_host and domain_in_set(fp_host, snap_ab.adblock_bypasses)):
                    if domain_in_set(hostname, snap_ab.adblock_domains):
                        return ShieldDecision("block", "adblock", hostname, upper_method, url)

        if upper_method in SAFE_HTTP_METHODS:
            return ShieldDecision("allow", "safe_method", hostname, upper_method, url)

        if scheme not in ("http", "https") or not hostname:
            return ShieldDecision("allow", "non_http", hostname, upper_method, url)

        with self._lock:
            snap = self._snapshot
            if not any(hostname_matches(hostname, pat) for pat in snap.shielded_patterns):
                return ShieldDecision("allow", "unshielded_domain", hostname, upper_method, url)

            lower_path = path.lower()
            for allow_host, prefix in snap.oauth_allowlist:
                if hostname_matches(hostname, allow_host):
                    if not prefix or lower_path.startswith(prefix.lower()):
                        return ShieldDecision(
                            "allow", "oauth_allowlist", hostname, upper_method, url
                        )

            budget = self._one_shot_overrides.get(hostname, 0)
            if budget > 0:
                if budget == 1:
                    self._one_shot_overrides.pop(hostname, None)
                else:
                    self._one_shot_overrides[hostname] = budget - 1
                return ShieldDecision(
                    action="allow",
                    reason="one_shot_override",
                    hostname=hostname,
                    method=upper_method,
                    url=url,
                    used_override=True,
                )

            return ShieldDecision("block", "read_only_shield", hostname, upper_method, url)
