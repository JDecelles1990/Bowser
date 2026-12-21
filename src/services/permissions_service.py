"""Service managing site permissions with ephemeral session-only isolation."""

from __future__ import annotations

from src.core.permissions import (
    EffectivePermission,
    PermissionDecision,
    PermissionType,
    SitePermissionRule,
    normalize_origin,
    resolve_permission,
)
from src.repositories.permissions_repo import PermissionsRepository
from src.services.settings_service import SettingsService


class PermissionsService:
    """Evaluates and persists per-origin permissions (never persisting allows for ephemeral tabs)."""

    def __init__(self, repo: PermissionsRepository, settings: SettingsService) -> None:
        self.repo = repo
        self.settings = settings
        self._ephemeral_overrides: dict[tuple[str, PermissionType], PermissionDecision] = {}

    def evaluate(
        self,
        url_or_origin: str,
        permission_type: PermissionType,
        *,
        is_ephemeral: bool = False,
    ) -> EffectivePermission:
        """Resolve effective permission ('allow', 'deny', or 'ask') for an origin."""
        origin = normalize_origin(url_or_origin)
        if not origin:
            return "deny"

        if is_ephemeral:
            ephem_decision = self._ephemeral_overrides.get((origin, permission_type))
            if ephem_decision is not None:
                return ephem_decision

        saved = self.repo.get_rule(origin, permission_type)
        default_policy = self.settings.get_permission_default(permission_type)
        return resolve_permission(
            origin,
            permission_type,
            saved_decision=saved.decision if saved is not None else None,
            default_policy=default_policy,
        )

    def record_decision(
        self,
        url_or_origin: str,
        permission_type: PermissionType,
        decision: PermissionDecision,
        *,
        persist: bool,
        is_ephemeral: bool = False,
    ) -> SitePermissionRule | None:
        """Record a user decision; ephemeral workspaces remain strictly session-only."""
        origin = normalize_origin(url_or_origin)
        if not origin or not persist:
            return None

        if is_ephemeral:
            self._ephemeral_overrides[(origin, permission_type)] = decision
            return None

        return self.repo.upsert_rule(origin, permission_type, decision)

    def list_rules(self) -> list[SitePermissionRule]:
        return self.repo.list_rules()

    def set_rule(
        self,
        url_or_origin: str,
        permission_type: PermissionType,
        decision: PermissionDecision,
    ) -> SitePermissionRule:
        origin = normalize_origin(url_or_origin)
        if not origin:
            raise ValueError(f"Invalid origin: {url_or_origin!r}")
        return self.repo.upsert_rule(origin, permission_type, decision)

    def remove_rule(self, rule_id: int) -> bool:
        return self.repo.delete_rule(rule_id)

    def clear_ephemeral_overrides(self) -> None:
        self._ephemeral_overrides.clear()
