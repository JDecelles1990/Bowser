"""Offscreen tests for external TTS/STT `--speak-stdin` bridge, shortcuts, and UI triggers."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from src.core.shortcuts import ShortcutRegistry
from src.core.tts_bridge import (
    TtsLaunchConfig,
    build_tts_command,
    prepare_speech_text,
)
from src.database.connection import DatabaseManager
from src.database.migrations import apply_migrations
from src.database.seed import seed_defaults_if_empty
from src.repositories.browser_repository import BrowserRepository
from src.repositories.settings_repo import SettingsRepository
from src.services.browser_service import BrowserService
from src.services.settings_service import SettingsService
from src.services.tts_bridge_service import (
    DEFAULT_TTS_TEST_PHRASE,
    TtsBridgeService,
    detect_default_tts_config,
)
from src.ui.main_window import MainWindow
from src.ui.stub_viewport import StubViewport


def _make_env(
    tmp_path: Path,
    *,
    auto_detect: bool = False,
    search_roots: tuple[Path, ...] | None = None,
) -> tuple[
    DatabaseManager,
    SettingsService,
    TtsBridgeService,
    list[tuple[list[str], bytes]],
    MainWindow,
]:
    db = DatabaseManager(tmp_path / "bowser.db")
    apply_migrations(db)
    seed_defaults_if_empty(db)
    service = BrowserService(BrowserRepository(db))
    settings_service = SettingsService(SettingsRepository(db))
    calls: list[tuple[list[str], bytes]] = []

    def _fake_launcher(cmd: list[str], payload: bytes) -> None:
        calls.append((list(cmd), bytes(payload)))

    tts_service = TtsBridgeService(
        settings_service,
        launcher=_fake_launcher,
        auto_detect=auto_detect,
        search_roots=search_roots,
    )
    clock = [0.0]
    win = MainWindow(
        service=service,
        shortcut_registry=ShortcutRegistry(),
        viewport_factory=lambda pk, eph, mode: StubViewport(pk, is_ephemeral=eph, view_mode=mode),
        settings_service=settings_service,
        tts_bridge_service=tts_service,
        data_dir=tmp_path,
        clock_ms=lambda: clock[0],
        capture_debounce_ms=60_000,
    )
    win.resize(1280, 800)
    win.show()
    return db, settings_service, tts_service, calls, win


def test_build_tts_command_and_prepare_speech_text() -> None:
    exe_cmd = build_tts_command(TtsLaunchConfig(executable_path=r"C:\Apps\TTS-STT.exe"))
    assert exe_cmd == [r"C:\Apps\TTS-STT.exe", "--speak-stdin"]

    py_cmd = build_tts_command(
        TtsLaunchConfig(
            executable_path=r"C:\Dev\TTS-STT\.venv\Scripts\pythonw.exe",
            script_path=r"C:\Dev\TTS-STT\main.py",
        )
    )
    assert py_cmd == [
        r"C:\Dev\TTS-STT\.venv\Scripts\pythonw.exe",
        r"C:\Dev\TTS-STT\main.py",
        "--speak-stdin",
    ]

    with pytest.raises(ValueError, match="empty"):
        build_tts_command(TtsLaunchConfig(executable_path="   "))

    raw = "  Bonjour\t\tà   Montréal\u2029\u2029Ça   va\r\n\r\n\r\ntrès   bien!  "
    assert prepare_speech_text(raw) == "Bonjour à Montréal\n\nÇa va\n\ntrès bien!"
    assert prepare_speech_text("   \t\u2029  ") == ""
    assert prepare_speech_text("abcdefghij", max_chars=5) == "abcde"
    assert prepare_speech_text("hello", max_chars=0) == ""


def test_tts_bridge_service_dispatch_encoding_and_autodetect(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "svc.db")
    apply_migrations(db)
    settings_service = SettingsService(SettingsRepository(db))
    calls: list[tuple[list[str], bytes]] = []

    def _fake_launcher(cmd: list[str], payload: bytes) -> None:
        calls.append((list(cmd), bytes(payload)))

    try:
        # Unconfigured with auto_detect disabled -> non-crashing configured=False
        svc = TtsBridgeService(
            settings_service,
            launcher=_fake_launcher,
            auto_detect=False,
        )
        empty_res = svc.speak_text("   ")
        assert empty_res.ok is False
        assert calls == []

        missing_res = svc.speak_text("Bonjour")
        assert missing_res.ok is False
        assert missing_res.configured is False
        assert "Settings" in missing_res.message
        assert calls == []

        # Missing script_path or exe_path also returns configured=False
        fake_root = tmp_path / "fake_tts"
        pyw = fake_root / ".venv" / "Scripts" / "pythonw.exe"
        pyw.parent.mkdir(parents=True)
        pyw.write_bytes(b"")
        main_py = fake_root / "main.py"
        main_py.write_text("# stub\n", encoding="utf-8")

        svc.save_config(str(pyw), str(fake_root / "missing.py"))
        bad_script = svc.speak_text("Test")
        assert bad_script.ok is False
        assert bad_script.configured is False
        assert calls == []

        # Valid source .venv launch preserves UTF-8 French Canadian accents
        svc.save_config(str(pyw), str(main_py))
        phrase = "Café résumé: l'élève vérifie l'état, ça fonctionne très bien!"
        ok_res = svc.speak_text(f"  {phrase}\u2029 ")
        assert ok_res.ok is True
        assert ok_res.configured is True
        assert ok_res.message == "Sent to TTS/STT"
        assert len(calls) == 1
        cmd, payload = calls[0]
        assert cmd == [str(pyw), str(main_py), "--speak-stdin"]
        assert payload == phrase.encode("utf-8")
        assert payload.decode("utf-8") == phrase

        # Auto-detect prefers packaged TTS-STT.exe over .venv pythonw.exe + main.py
        detected_venv = detect_default_tts_config(search_roots=(fake_root,))
        assert detected_venv == TtsLaunchConfig(executable_path=str(pyw), script_path=str(main_py))

        packaged = fake_root / "dist" / "TTS-STT" / "TTS-STT.exe"
        packaged.parent.mkdir(parents=True)
        packaged.write_bytes(b"")
        detected_exe = detect_default_tts_config(search_roots=(fake_root,))
        assert detected_exe == TtsLaunchConfig(executable_path=str(packaged), script_path="")
    finally:
        db.close()


def test_tts_ui_triggers_shortcut_and_settings_page(
    qapp, tmp_path: Path, monkeypatch  # noqa: ANN001
) -> None:
    fake_root = tmp_path / "TTS-STT"
    packaged = fake_root / "dist" / "TTS-STT" / "TTS-STT.exe"
    packaged.parent.mkdir(parents=True)
    packaged.write_bytes(b"")

    db, settings_service, _tts_service, calls, win = _make_env(
        tmp_path,
        auto_detect=False,
        search_roots=(fake_root,),
    )
    try:
        # 1) Unconfigured state shows calm guidance toast instead of crashing
        res = win.speak_text_aloud("Bonjour le monde")
        assert res.ok is False and res.configured is False
        assert "Settings" in win.toast._label.text()
        assert calls == []

        # 2) SettingsPage: Auto-Detect, Browse, persistence, and Test Speech
        win.set_settings_visible(True)
        qapp.processEvents()
        sp = win.settings_page
        assert sp.tts_exe_input.text() == ""
        assert sp.tts_script_input.text() == ""

        sp.tts_auto_detect_btn.click()
        qapp.processEvents()
        assert sp.tts_exe_input.text() == str(packaged)
        assert sp.tts_script_input.text() == ""
        assert settings_service.get_tts_executable_path() == str(packaged)

        # Browse updates script and executable through mockable _choose_open_path
        alt_pyw = fake_root / ".venv" / "Scripts" / "pythonw.exe"
        alt_pyw.parent.mkdir(parents=True)
        alt_pyw.write_bytes(b"")
        alt_main = fake_root / "main.py"
        alt_main.write_text("# stub\n", encoding="utf-8")

        monkeypatch.setattr(sp, "_choose_open_path", lambda *_a, **_k: str(alt_pyw))
        sp.tts_exe_browse_btn.click()
        monkeypatch.setattr(sp, "_choose_open_path", lambda *_a, **_k: str(alt_main))
        sp.tts_script_browse_btn.click()
        assert settings_service.get_tts_executable_path() == str(alt_pyw)
        assert settings_service.get_tts_script_path() == str(alt_main)

        sp.tts_test_btn.click()
        qapp.processEvents()
        assert len(calls) == 1
        assert calls[-1] == (
            [str(alt_pyw), str(alt_main), "--speak-stdin"],
            DEFAULT_TTS_TEST_PHRASE.encode("utf-8"),
        )

        # 3) SelectionQuickPill 🔊 button has NoFocus and dispatches selected text
        win.set_settings_visible(False)
        qapp.processEvents()
        assert win.selection_quick_pill.read_aloud_btn.focusPolicy() == Qt.FocusPolicy.NoFocus
        win.on_selection_quick_pill_requested("Écouter ceci", (400, 300))
        qapp.processEvents()
        assert win.selection_quick_pill.isVisible()
        win.selection_quick_pill.read_aloud_btn.click()
        qapp.processEvents()
        assert not win.selection_quick_pill.isVisible()
        assert calls[-1][1].decode("utf-8") == "Écouter ceci"
        assert "TTS/STT" in win.toast._label.text()

        # 4) Main StubViewport right-click 🔊 callback
        main_vp = win.active_viewport()
        assert isinstance(main_vp, StubViewport)
        main_vp.trigger_stub_read_aloud("Sélection principale")
        assert calls[-1][1].decode("utf-8") == "Sélection principale"

        # 5) SidePane StubViewport right-click 🔊 callback
        win.open_google_search_in_side_panel("Requête")
        qapp.processEvents()
        side_vp = win.side_pane.viewport
        assert isinstance(side_vp, StubViewport)
        side_vp.trigger_stub_read_aloud("Panneau latéral")
        assert calls[-1][1].decode("utf-8") == "Panneau latéral"

        # 6) AIPopover 🔊 button reads AI result aloud
        win.ai_popover.show_result("explain_selection", "Explication très claire.", "selection")
        qapp.processEvents()
        win.ai_popover.read_aloud_btn.click()
        qapp.processEvents()
        assert calls[-1][1].decode("utf-8") == "Explication très claire."

        # 7) Ctrl+Alt+T shortcut reads active viewport selection aloud
        main_vp.set_stub_selection_text("Texte raccourci Ctrl+Alt+T")
        assert win.shortcut_registry.resolve("Ctrl+Alt+T") == "read_selection_aloud"
        win.handle_action("read_selection_aloud")
        qapp.processEvents()
        assert calls[-1][1].decode("utf-8") == "Texte raccourci Ctrl+Alt+T"
    finally:
        win.close()
        db.close()
