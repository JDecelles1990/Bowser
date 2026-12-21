"""Service orchestrating Read-Only Shield, Ad-Block rules, and live ShieldPolicy snapshots."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from src.core.adblock_parser import parse_adblock_lines
from src.core.models import ShieldRule
from src.core.shield_policy import ShieldPolicy, ShieldSnapshot, hostname_matches, normalize_hostname
from src.repositories.shield_repo import ShieldRepository


class ShieldService:
    """Bridges SQLite `shield_rules` and ad-block tables with lock-safe `ShieldPolicy`."""

    def __init__(
        self,
        repo: ShieldRepository,
        policy: ShieldPolicy | None = None,
        *,
        settings_service: Any | None = None,
    ) -> None:
        self.repo = repo
        self.policy = policy or ShieldPolicy()
        self.settings_service = settings_service
        self.reload_policy()

    def reload_policy(self) -> ShieldSnapshot:
        """Rebuild and atomically swap the immutable policy snapshot from SQLite."""
        rules = self.repo.list_rules(enabled_only=True)
        shielded = tuple(r.domain_pattern for r in rules if r.rule_kind == "shield")
        allowlist = tuple(
            (r.domain_pattern, r.path_prefix) for r in rules if r.rule_kind == "oauth_allowlist"
        )
        adblock_enabled = (
            bool(self.settings_service.get_adblock_enabled())
            if self.settings_service is not None
            else True
        )
        adblock_domains = self.repo.list_adblock_domains()
        adblock_bypasses = frozenset(self.repo.list_adblock_bypasses())
        snap = ShieldSnapshot(
            shielded_patterns=shielded,
            oauth_allowlist=allowlist,
            adblock_enabled=adblock_enabled,
            adblock_domains=adblock_domains,
            adblock_bypasses=adblock_bypasses,
        )
        self.policy.replace_snapshot(snap)
        return snap

    def is_shielded(self, hostname: str) -> bool:
        """Return True if `hostname` is currently protected by Read-Only Shield."""
        return self.policy.is_hostname_shielded(hostname)

    def shield_domain(self, domain_pattern: str) -> ShieldRule | None:
        """Enable Read-Only Shield for `domain_pattern` (exact or `*.domain.com`)."""
        normalized = normalize_hostname(domain_pattern)
        if not normalized:
            return None
        rule = self.repo.upsert_rule(normalized, "shield", enabled=True)
        self.reload_policy()
        return rule

    def unshield_domain(self, hostname_or_pattern: str) -> bool:
        """Remove exact or matching wildcard Read-Only Shield rules covering `hostname_or_pattern`."""
        normalized = normalize_hostname(hostname_or_pattern)
        if not normalized:
            return False

        deleted = self.repo.delete_rule(normalized, rule_kind="shield")
        for rule in self.repo.list_rules(enabled_only=True, rule_kind="shield"):
            if hostname_matches(normalized, rule.domain_pattern):
                if self.repo.delete_rule(rule.domain_pattern, rule_kind="shield"):
                    deleted = True

        self.policy.clear_overrides(normalized)
        self.reload_policy()
        return deleted

    def toggle_domain(self, hostname: str) -> bool:
        """Toggle Read-Only Shield for `hostname`; returns the new shielded state."""
        normalized = normalize_hostname(hostname)
        if not normalized:
            return False
        if self.is_shielded(normalized):
            self.unshield_domain(normalized)
            return False
        self.shield_domain(normalized)
        return True

    def grant_one_shot(self, hostname: str, count: int = 1) -> None:
        """Grant a temporary 1-shot mutating request override for `hostname`."""
        self.policy.grant_one_shot_override(hostname, count=count)

    def add_oauth_allowlist(self, domain_pattern: str, path_prefix: str = "") -> ShieldRule:
        """Persist an OAuth/SSO bypass rule and refresh the live policy snapshot."""
        rule = self.repo.upsert_rule(
            domain_pattern,
            "oauth_allowlist",
            path_prefix=path_prefix,
            enabled=True,
        )
        self.reload_policy()
        return rule

    def list_rules(self) -> list[ShieldRule]:
        return self.repo.list_rules(enabled_only=False)

    # ------------------------------------------------------------------
    # Built-In Host & Ad-Blocker
    # ------------------------------------------------------------------

    def is_adblock_enabled(self) -> bool:
        return self.policy.is_adblock_enabled()

    def set_adblock_enabled(self, enabled: bool) -> bool:
        val = bool(enabled)
        if self.settings_service is not None:
            self.settings_service.set_adblock_enabled(val)
            self.reload_policy()
        else:
            snap = self.policy.snapshot()
            self.policy.replace_snapshot(
                ShieldSnapshot(
                    shielded_patterns=snap.shielded_patterns,
                    oauth_allowlist=snap.oauth_allowlist,
                    adblock_enabled=val,
                    adblock_domains=snap.adblock_domains,
                    adblock_bypasses=snap.adblock_bypasses,
                )
            )
        return val

    def count_adblock_domains(self) -> int:
        return self.repo.count_adblock_domains()

    def import_adblock_lines(self, lines: Iterable[str], source: str = "import") -> int:
        domains = parse_adblock_lines(lines)
        if not domains:
            return 0
        inserted = self.repo.import_adblock_domains(domains, source=source)
        self.reload_policy()
        return inserted

    def import_adblock_file(self, file_path: Path) -> int:
        p = Path(file_path)
        text = p.read_text(encoding="utf-8", errors="ignore")
        return self.import_adblock_lines(text.splitlines(), source=p.name)

    def list_adblock_bypasses(self) -> list[str]:
        return self.repo.list_adblock_bypasses()

    def is_site_adblock_bypassed(self, hostname: str) -> bool:
        return self.policy.is_adblock_bypassed(hostname)

    def add_adblock_bypass(self, hostname: str) -> str:
        saved = self.repo.add_adblock_bypass(hostname)
        if saved:
            self.reload_policy()
        return saved

    def remove_adblock_bypass(self, hostname: str) -> bool:
        removed = self.repo.remove_adblock_bypass(hostname)
        if removed:
            self.reload_policy()
        return removed

    def toggle_site_adblock_bypass(self, hostname: str) -> bool:
        """Toggle per-site ad-block bypass; returns True when site is now bypassed (paused)."""
        normalized = normalize_hostname(hostname)
        if not normalized:
            return False
        if self.is_site_adblock_bypassed(normalized):
            # Remove exact and any matching parent bypass.
            self.repo.remove_adblock_bypass(normalized)
            for bypass in list(self.repo.list_adblock_bypasses()):
                if normalized == bypass or normalized.endswith(f".{bypass}"):
                    self.repo.remove_adblock_bypass(bypass)
            self.reload_policy()
            return False
        self.repo.add_adblock_bypass(normalized)
        self.reload_policy()
        return True
