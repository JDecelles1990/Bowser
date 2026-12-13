"""Tests for bowser:// URI parsing, scoped QLocalServer IPC, and MainWindow routing."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from src.core.shortcuts import ShortcutRegistry
from src.core.uri_router import (
    OpenUrlRequest,
    deserialize_ipc_request,
    parse_bowser_uri,
    serialize_ipc_request,
)
from src.database.connection import DatabaseManager
from src.repositories.browser_repository import BrowserRepository
from src.services.browser_service import BrowserService
from src.services.ipc_bridge import BowserSingleInstance, server_name_for_data_dir
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def test_bowser_uri_parsing_and_rejection() -> None:
    req = parse_bowser_uri(
        "bowser://open?workspace=Work&url=https%3A%2F%2Fdocs.python.org%2F3%2F%3Fq%3Dwal&ephemeral=0"
    )
    assert req == OpenUrlRequest(
        url="https://docs.python.org/3/?q=wal",
        workspace="Work",
        ephemeral=False,
    )

    ephem_req = parse_bowser_uri(
        "bowser://open?workspace=Incident%207&url=https%3A%2F%2Fgithub.com%2Fissues&ephemeral=1"
    )
    assert ephem_req == OpenUrlRequest(
        url="https://github.com/issues",
        workspace="Incident 7",
        ephemeral=True,
    )

    for bad_uri in (
        "",
        "https://example.com",
        "bowser://delete?url=https://example.com",
        "bowser://open?workspace=Work",
        "bowser://open?url=javascript:alert(1)",
        "bowser://open?url=https://example.com&ephemeral=maybe",
    ):
        with pytest.raises(ValueError):
            parse_bowser_uri(bad_uri)

    raw = serialize_ipc_request(ephem_req)
    assert deserialize_ipc_request(raw) == ephem_req


def test_single_instance_ipc_roundtrip_scoped_by_data_dir(qapp, tmp_path: Path) -> None:  # noqa: ANN001
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    assert server_name_for_data_dir(dir_a) != server_name_for_data_dir(dir_b)

    primary = BowserSingleInstance(dir_a, parent=qapp)
    received: list[OpenUrlRequest] = []
    primary.open_request_received.connect(received.append)
    assert primary.start_listening() is True

    secondary = BowserSingleInstance(dir_a, parent=qapp)
    try:
        outbound = OpenUrlRequest(
            url="https://linear.app/issue/123",
            workspace="Lab",
            ephemeral=False,
        )
        assert secondary.try_forward_to_running(outbound, timeout_ms=1000) is True

        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and not received:
            qapp.processEvents()
            time.sleep(0.01)

        assert received == [outbound]
    finally:
        primary.close()
        qapp.processEvents()
        secondary.deleteLater()
        primary.deleteLater()
        qapp.processEvents()


def test_main_window_external_request_switches_workspace_and_ephemeral(
    qapp,  # noqa: ANN001
    db: DatabaseManager,
    tmp_path: Path,
) -> None:
    service = BrowserService(BrowserRepository(db))
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        data_dir=tmp_path,
        capture_debounce_ms=60_000,
    )
    win.show()
    try:
        win.open_external_request(
            OpenUrlRequest(url="https://pytest.org", workspace="Lab", ephemeral=False)
        )
        assert win.active_workspace().name == "Lab"
        assert win.active_viewport().current_url() == "https://pytest.org"

        win.open_external_request(
            OpenUrlRequest(
                url="https://status.example.com",
                workspace="T-Notes Handoff",
                ephemeral=True,
            )
        )
        assert win.active_workspace().kind == "ephemeral"
        assert win.active_workspace().name == "T-Notes Handoff"
        assert win.active_viewport().current_url() == "https://status.example.com"
    finally:
        win.close()
