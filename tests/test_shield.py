"""Tests for Domain-Scoped Read-Only Shield policy, service, and UI wiring."""

from __future__ import annotations

import threading

from src.core.shield_policy import (
    ShieldPolicy,
    ShieldSnapshot,
    hostname_matches,
    scrub_tracking_params,
)
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.repositories.shield_repo import ShieldRepository
from src.services.browser_service import BrowserService
from src.services.shield_service import ShieldService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_hostname_matching_exact_and_wildcard() -> None:
    assert hostname_matches("prod.internal.com", "prod.internal.com")
    assert hostname_matches("PROD.INTERNAL.COM.", "prod.internal.com")
    assert not hostname_matches("staging.internal.com", "prod.internal.com")

    assert hostname_matches("app.example.com", "*.example.com")
    assert hostname_matches("deep.sub.example.com", "*.example.com")
    assert not hostname_matches("example.com", "*.example.com")
    assert not hostname_matches("notexample.com", "*.example.com")


def test_tracking_param_scrubber_and_main_frame_only_policy() -> None:
    dirty = "https://docs.example.com/guide?utm_source=nl&id=42&fbclid=abc&gclid=xyz&mc_cid=1&mc_eid=2#sec"
    cleaned = scrub_tracking_params(dirty)
    assert cleaned == "https://docs.example.com/guide?id=42#sec"
    # Already clean URL must return verbatim so interceptors do not redirect-loop
    assert scrub_tracking_params(cleaned) is cleaned

    policy = ShieldPolicy()
    main_decision = policy.evaluate(dirty, "GET", is_main_frame=True)
    assert main_decision.action == "redirect"
    assert main_decision.scrubbed_url == cleaned

    # Subresources / XHR must NOT trigger tracking-param redirects
    sub_decision = policy.evaluate(dirty, "GET", is_main_frame=False)
    assert sub_decision.action == "allow"
    assert sub_decision.scrubbed_url is None


def test_shield_verb_blocking_oauth_allowlist_and_one_shot_override(db: DatabaseManager) -> None:
    shield_svc = ShieldService(ShieldRepository(db))
    shield_svc.shield_domain("*.prod.corp")
    shield_svc.shield_domain("github.com")
    shield_svc.add_oauth_allowlist("api.prod.corp", "/oauth2/token")

    policy = shield_svc.policy

    # Safe methods always allowed
    for safe_method in ("GET", "HEAD", "OPTIONS"):
        assert policy.evaluate("https://app.prod.corp/items", safe_method).action == "allow"

    # Mutating methods blocked on shielded wildcard domain
    for bad_method in ("POST", "PUT", "PATCH", "DELETE"):
        decision = policy.evaluate("https://app.prod.corp/items", bad_method)
        assert decision.action == "block"
        assert decision.reason == "read_only_shield"

    # Unshielded domain allows POST
    assert policy.evaluate("https://unshielded.org/submit", "POST").action == "allow"

    # SQLite-configured OAuth/SSO allowlist bypasses Read-Only block
    oauth_decision = policy.evaluate("https://api.prod.corp/oauth2/token", "POST")
    assert oauth_decision.action == "allow"
    assert oauth_decision.reason == "oauth_allowlist"

    github_oauth = policy.evaluate("https://github.com/login/oauth/access_token", "POST")
    assert github_oauth.action == "allow"
    assert github_oauth.reason == "oauth_allowlist"

    # 1-shot override permits exactly 1 mutating request, then re-blocks
    shield_svc.grant_one_shot("app.prod.corp", count=1)
    first_post = policy.evaluate("https://app.prod.corp/items", "POST")
    assert first_post.action == "allow"
    assert first_post.used_override is True
    assert first_post.reason == "one_shot_override"

    second_post = policy.evaluate("https://app.prod.corp/items", "POST")
    assert second_post.action == "block"


def test_shield_policy_thread_safe_snapshot_swap() -> None:
    policy = ShieldPolicy(ShieldSnapshot(shielded_patterns=("a.example.com",)))
    errors: list[Exception] = []

    def _reader() -> None:
        try:
            for _ in range(300):
                policy.evaluate("https://a.example.com/mutate", "POST")
                policy.evaluate("https://b.example.com/mutate", "POST")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def _writer() -> None:
        try:
            for idx in range(100):
                pats = ("a.example.com",) if idx % 2 == 0 else ("b.example.com",)
                policy.replace_snapshot(ShieldSnapshot(shielded_patterns=pats))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_reader), threading.Thread(target=_writer)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert not errors


def test_main_window_shield_toggle_and_blocked_toast_burst(qapp, db: DatabaseManager) -> None:  # noqa: ANN001
    service = BrowserService(BrowserRepository(db))
    shield_svc = ShieldService(ShieldRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        shield_service=shield_svc,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        win._on_spotlight_submitted("https://console.aws.amazon.com/ec2")
        assert shield_svc.is_shielded("console.aws.amazon.com") is False

        # Ctrl+Alt+R toggles shield ON
        win.handle_action("toggle_read_only_shield")
        assert shield_svc.is_shielded("console.aws.amazon.com") is True
        assert win.top_pill.shield_btn.property("shielded") is True

        # Simulate rapid SPA burst of 4 blocked POST requests
        for _ in range(4):
            win.on_shield_request_blocked(
                "console.aws.amazon.com",
                "POST",
                "https://console.aws.amazon.com/api/terminate",
            )
        win.shield_toast.flush_pending()
        assert win.shield_toast.isVisible() is True
        assert win.shield_toast.blocked_count_for("console.aws.amazon.com") == 4
        assert "Blocked 4 POST requests" in win.shield_toast._message.text()
        assert win.top_pill.shield_btn.property("blocked") is True

        # 1-click Allow Once grants 1-shot override
        win.shield_toast.allow_once_btn.click()
        assert shield_svc.policy.remaining_overrides("console.aws.amazon.com") == 1

        # 1-click Unshield disables shield for the domain
        win.on_shield_request_blocked(
            "console.aws.amazon.com",
            "DELETE",
            "https://console.aws.amazon.com/api/item",
        )
        win.shield_toast.unshield_btn.click()
        assert shield_svc.is_shielded("console.aws.amazon.com") is False
        assert win.top_pill.shield_btn.property("shielded") is False
    finally:
        win.close()
