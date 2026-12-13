"""Service orchestrating Read-Only Shield rules and live ShieldPolicy snapshots."""

from __future__ import annotations

from src.core.models import ShieldRule
from src.core.shield_policy import ShieldPolicy, ShieldSnapshot, hostname_matches, normalize_hostname
from src.repositories.shield_repo import ShieldRepository


class ShieldService:
    """Bridges SQLite `shield_rules` persistence with the lock-safe `ShieldPolicy`."""

    def __init__(
        self,
        repo: ShieldRepository,
        policy: ShieldPolicy | None = None,
    ) -> None:
        self.repo = repo
        self.policy = policy or ShieldPolicy()
        self.reload_policy()

    def reload_policy(self) -> ShieldSnapshot:
        """Rebuild and atomically swap the immutable policy snapshot from SQLite."""
        rules = self.repo.list_rules(enabled_only=True)
        shielded = tuple(r.domain_pattern for r in rules if r.rule_kind == "shield")
        allowlist = tuple(
            (r.domain_pattern, r.path_prefix) for r in rules if r.rule_kind == "oauth_allowlist"
        )
        snap = ShieldSnapshot(shielded_patterns=shielded, oauth_allowlist=allowlist)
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
