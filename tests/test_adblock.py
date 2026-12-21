"""Offscreen tests for Pass 8 built-in host & tracker ad-blocker."""

from __future__ import annotations

from pathlib import Path

from src.core.adblock_parser import DEFAULT_ADBLOCK_DOMAINS, parse_adblock_lines
from src.core.shield_policy import ShieldPolicy, ShieldSnapshot, domain_in_set
from src.core.shortcuts import ShortcutRegistry
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.repositories.browser_repository import BrowserRepository
from src.repositories.settings_repo import SettingsRepository
from src.repositories.shield_repo import ShieldRepository
from src.services.browser_service import BrowserService
from src.services.settings_service import SettingsService
from src.services.shield_service import ShieldService
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_adblock_parser_formats_and_ignores_comments_and_localhost() -> None:
    lines = [
        "# Hosts comment",
        "! EasyList comment",
        "",
        "0.0.0.0 localhost",
        "127.0.0.1 localhost.localdomain",
        "::1 ip6-localhost",
        "0.0.0.0 ads.example.com # inline comment",
        "127.0.0.1 tracker.foo.test metric.foo.test",
        "plain-ad.net",
        "||banner.adnet.org^",
        "||pixel.adnet.org^$third-party",
        "@@||allowed.example.com^",
        "example.com##.ad-banner",
        "||wildcard.*.com^",
        "192.168.1.1",
        "not_a_domain",
    ]
    parsed = parse_adblock_lines(lines)
    assert parsed == {
        "ads.example.com",
        "tracker.foo.test",
        "metric.foo.test",
        "plain-ad.net",
        "banner.adnet.org",
        "pixel.adnet.org",
    }


def test_shield_policy_adblock_suffix_matching_bypass_and_main_frame_immunity() -> None:
    domains = frozenset({"adnet.com", "doubleclick.net"})
    assert domain_in_set("a.b.adnet.com", domains) is True
    assert domain_in_set("adnet.com", domains) is True
    assert domain_in_set("notadnet.com", domains) is False

    policy = ShieldPolicy(
        ShieldSnapshot(
            adblock_enabled=True,
            adblock_domains=domains,
            adblock_bypasses=frozenset({"trusted.example"}),
        )
    )

    # Subresource matching domain suffix -> blocked with reason 'adblock'
    dec = policy.evaluate(
        "https://px.srv.doubleclick.net/collect?x=1",
        "GET",
        is_main_frame=False,
        first_party_host="news.example",
    )
    assert dec.action == "block"
    assert dec.reason == "adblock"

    # First-party bypass pauses blocking for that site's subresources
    dec_bypass = policy.evaluate(
        "https://px.srv.doubleclick.net/collect?x=1",
        "GET",
        is_main_frame=False,
        first_party_host="sub.trusted.example",
    )
    assert dec_bypass.action == "allow"

    # Main-frame navigation is NEVER blocked by ad-block rules
    dec_main = policy.evaluate(
        "https://adnet.com/about",
        "GET",
        is_main_frame=True,
        first_party_host="adnet.com",
    )
    assert dec_main.action == "allow"

    # Global off disables ad-blocking immediately
    policy.replace_snapshot(
        ShieldSnapshot(
            adblock_enabled=False,
            adblock_domains=domains,
            adblock_bypasses=frozenset(),
        )
    )
    assert (
        policy.evaluate(
            "https://px.doubleclick.net/x",
            "GET",
            is_main_frame=False,
            first_party_host="news.example",
        ).action
        == "allow"
    )


def test_migration_009_adblock_ui_import_bypass_and_no_shield_toast(
    qapp, tmp_path: Path  # noqa: ANN001
) -> None:
    db = DatabaseManager(tmp_path / "adblock.db")
    try:
        applied = apply_migrations(db)
        assert 9 in applied
        assert apply_migrations(db) == []

        settings_svc = SettingsService(SettingsRepository(db))
        shield_svc = ShieldService(ShieldRepository(db), settings_service=settings_svc)
        assert shield_svc.count_adblock_domains() >= len(DEFAULT_ADBLOCK_DOMAINS)

        browser_svc = BrowserService(BrowserRepository(db))
        win = MainWindow(
            service=browser_svc,
            shortcut_registry=ShortcutRegistry(),
            viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
            shield_service=shield_svc,
            settings_service=settings_svc,
            data_dir=tmp_path,
            capture_debounce_ms=60_000,
        )
        win.show()
        try:
            vp = win.active_viewport()
            assert isinstance(vp, StubViewport)
            vp.load_url("https://news.example.com/")
            qapp.processEvents()

            # Ad-block counter increments and updates tooltip WITHOUT firing ShieldBlockedToast
            win.on_ad_blocked("news.example.com")
            win.on_ad_blocked("news.example.com")
            qapp.processEvents()
            assert win.shield_toast.isVisible() is False
            assert "2 blocked" in win.top_pill.adblock_btn.toolTip()

            # TopGlassPill 🚫 toggles per-site bypass
            win.top_pill.adblock_btn.click()
            qapp.processEvents()
            assert shield_svc.is_site_adblock_bypassed("news.example.com") is True
            assert win.top_pill.adblock_btn.property("bypassed") is True

            # SettingsPage: import hosts file, view bypass, remove bypass, toggle global off
            hosts_file = tmp_path / "custom_hosts.txt"
            hosts_file.write_text(
                "# Custom list\n0.0.0.0 promo.custom-ad.test\n||beacon.custom-ad.test^\n",
                encoding="utf-8",
            )
            win.set_settings_visible(True)
            qapp.processEvents()
            inserted = win.settings_page.import_adblock_file_path(hosts_file)
            assert inserted == 2
            assert "promo.custom-ad.test" in shield_svc.policy.snapshot().adblock_domains
            assert "beacon.custom-ad.test" in shield_svc.policy.snapshot().adblock_domains

            assert win.settings_page.adblock_bypass_list.count() == 1
            win.settings_page.adblock_bypass_list.setCurrentRow(0)
            win.settings_page._on_remove_adblock_bypass()
            assert shield_svc.is_site_adblock_bypassed("news.example.com") is False

            win.settings_page.adblock_enabled_cb.setChecked(False)
            qapp.processEvents()
            assert shield_svc.is_adblock_enabled() is False
            assert settings_svc.get_adblock_enabled() is False
        finally:
            win.close()
    finally:
        db.close()
