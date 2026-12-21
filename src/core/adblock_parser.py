"""Pure-Python hosts, plain-domain, and simple EasyList domain rule parser."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable

_HOSTS_PREFIXES = frozenset({"0.0.0.0", "127.0.0.1", "::", "::1"})
_LOCALHOST_NAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "local",
        "broadcasthost",
        "ip6-localhost",
        "ip6-loopback",
        "ip6-allnodes",
        "ip6-allrouters",
    }
)
_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

DEFAULT_ADBLOCK_DOMAINS: tuple[str, ...] = (
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "adservice.google.com",
    "pagead2.googlesyndication.com",
    "google-analytics.com",
    "googletagmanager.com",
    "connect.facebook.net",
    "ads.twitter.com",
    "analytics.tiktok.com",
    "taboola.com",
    "outbrain.com",
    "criteo.com",
    "adnxs.com",
    "rubiconproject.com",
    "pubmatic.com",
    "openx.net",
    "scorecardresearch.com",
    "quantserve.com",
    "hotjar.com",
    "clarity.ms",
    "mixpanel.com",
)


def _normalize_valid_domain(raw: str) -> str | None:
    candidate = (raw or "").strip().rstrip(".").lower()
    if not candidate or "." not in candidate:
        return None
    if candidate in _LOCALHOST_NAMES:
        return None
    if any(ch in candidate for ch in ("/", "*", " ", "\t", "?", ":", "[", "]")):
        return None
    try:
        ipaddress.ip_address(candidate)
        return None
    except ValueError:
        pass
    labels = candidate.split(".")
    if len(labels) < 2:
        return None
    if any(not _LABEL_RE.match(lbl) for lbl in labels):
        return None
    return candidate


def parse_adblock_lines(lines: Iterable[str]) -> set[str]:
    """Parse hosts files, plain domain lists, and simple EasyList `||domain^` rules."""
    domains: set[str] = set()
    for raw_line in lines:
        line = (raw_line or "").strip()
        if not line:
            continue
        if line.startswith(("#", "!", "@@", "[")):
            continue
        if "##" in line or "#@#" in line or "#?#" in line:
            continue

        # Strip inline `#` comments used in hosts files.
        if "#" in line:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue

        # EasyList domain-anchor syntax: `||ads.example.com^` or `||ads.example.com^$third-party`
        if line.startswith("||"):
            body = line[2:]
            body = body.split("$", 1)[0]
            body = body.split("^", 1)[0]
            dom = _normalize_valid_domain(body)
            if dom is not None:
                domains.add(dom)
            continue

        tokens = line.split()
        if len(tokens) >= 2 and tokens[0] in _HOSTS_PREFIXES:
            for tok in tokens[1:]:
                dom = _normalize_valid_domain(tok)
                if dom is not None:
                    domains.add(dom)
            continue

        if len(tokens) == 1:
            dom = _normalize_valid_domain(tokens[0])
            if dom is not None:
                domains.add(dom)

    return domains
