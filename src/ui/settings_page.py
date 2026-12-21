"""Native Dark Neon Glass Settings Page (QStackedWidget Index 2, zero sqlite3 imports)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.permissions import (
    ALL_PERMISSION_TYPES,
    PERMISSION_EMOJIS,
    PERMISSION_LABELS,
    PermissionType,
)
from src.core.shortcuts import ShortcutRegistry
from src.services.browser_service import BrowserService
from src.services.capture_service import CaptureService
from src.services.ollama_client import OllamaClient
from src.services.permissions_service import PermissionsService
from src.services.settings_service import PerformanceSettings, SettingsService
from src.services.shield_service import ShieldService
from src.services.tts_bridge_service import DEFAULT_TTS_TEST_PHRASE, TtsBridgeService
from src.services.web_memory_service import WebMemoryService


class SettingsPage(QWidget):
    """4-section native Dark Neon Glass settings view mounted at MainWindow.stack index 2."""

    back_requested = Signal()
    open_url_requested = Signal(str, str)
    runtime_settings_changed = Signal()
    test_ollama_requested = Signal()
    export_completed = Signal(str)
    links_imported = Signal(str)
    tts_feedback = Signal(str, bool)

    def __init__(
        self,
        *,
        settings_service: SettingsService,
        permissions_service: PermissionsService,
        shield_service: ShieldService,
        web_memory_service: WebMemoryService,
        capture_service: CaptureService,
        shortcut_registry: ShortcutRegistry,
        data_dir: Path,
        browser_service: BrowserService | None = None,
        ollama_client: OllamaClient | None = None,
        tts_bridge_service: TtsBridgeService | None = None,
        active_workspace_provider: Callable[[], int | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self.settings_service = settings_service
        self.permissions_service = permissions_service
        self.shield_service = shield_service
        self.web_memory_service = web_memory_service
        self.capture_service = capture_service
        self.shortcut_registry = shortcut_registry
        self.data_dir = data_dir
        self.browser_service = browser_service
        self.ollama_client = ollama_client
        self.tts_bridge_service = tts_bridge_service
        self._active_workspace_provider = active_workspace_provider
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 36, 18, 16)
        root.setSpacing(12)

        # Top header bar
        header = QFrame(self)
        header.setObjectName("OverviewCommandBar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 10, 14, 10)
        header_layout.setSpacing(10)

        title = QLabel("⚙️ Bowser Settings", header)
        title.setProperty("class", "SectionTitle")
        self.back_btn = QPushButton("← Back", header)
        self.back_btn.setObjectName("SettingsBackBtn")
        self.back_btn.setProperty("class", "ActionPillBtn")
        self.back_btn.setToolTip("Return to Focus Canvas (Esc)")
        self.back_btn.clicked.connect(self.back_requested)

        header_layout.addWidget(title)
        header_layout.addStretch(1)
        header_layout.addWidget(self.back_btn)
        root.addWidget(header)

        # Body: left vertical section nav + right stacked sections
        body = QHBoxLayout()
        body.setSpacing(14)

        self.nav_list = QListWidget(self)
        self.nav_list.setObjectName("SettingsNavList")
        self.nav_list.setFixedWidth(230)
        self.nav_list.addItems(
            [
                "⚡ Performance & GPU",
                "🎙️ Site Permissions",
                "🛡️ Shield & Privacy",
                "✨ Local AI & Info",
                "📦 Backup & Export",
            ]
        )
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)

        self.section_stack = QStackedWidget(self)
        self.section_stack.addWidget(self._build_performance_section())
        self.section_stack.addWidget(self._build_permissions_section())
        self.section_stack.addWidget(self._build_privacy_section())
        self.section_stack.addWidget(self._build_ai_info_section())
        self.section_stack.addWidget(self._build_export_section())

        body.addWidget(self.nav_list)
        body.addWidget(self.section_stack, stretch=1)
        root.addLayout(body, stretch=1)

        self.nav_list.setCurrentRow(0)
        self._exclusion_ids: list[int] = []
        self._redaction_ids: list[int] = []
        self._redaction_states: list[bool] = []

    # ------------------------------------------------------------------
    # Section Builders
    # ------------------------------------------------------------------

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(inner)
        return area

    def _make_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        card.setObjectName("SettingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        lbl = QLabel(title, card)
        lbl.setProperty("class", "SectionTitle")
        layout.addWidget(lbl)
        return card, layout

    def _build_performance_section(self) -> QWidget:
        inner = QWidget(self)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        card, cl = self._make_card("⚡ Performance & GPU Acceleration")
        self.hw_accel_cb = QCheckBox("Enable Hardware Acceleration (GPU)", card)
        self.gpu_raster_cb = QCheckBox("Enable GPU Rasterization & Zero-Copy", card)
        self.smooth_scroll_cb = QCheckBox("Enable Smooth Scrolling Animations", card)

        api_row = QHBoxLayout()
        api_lbl = QLabel("Graphics API:", card)
        self.graphics_api_combo = QComboBox(card)
        self.graphics_api_combo.setObjectName("GraphicsApiCombo")
        for label, value in (
            ("Auto", "auto"),
            ("D3D11", "d3d11"),
            ("OpenGL", "opengl"),
            ("Software", "software"),
        ):
            self.graphics_api_combo.addItem(label, value)
        api_row.addWidget(api_lbl)
        api_row.addWidget(self.graphics_api_combo)
        api_row.addStretch(1)

        note = QLabel(
            "Restart Bowser to apply Hardware Acceleration, GPU Rasterization, or Graphics API changes. "
            "If your GPU driver crashes on startup, launch with --no-gpu or select Software/OpenGL.",
            card,
        )
        note.setProperty("class", "MutedLabel")
        note.setWordWrap(True)

        self.open_gpu_btn = QPushButton("Open chrome://gpu", card)
        self.open_gpu_btn.setObjectName("OpenChromeGpuBtn")
        self.open_gpu_btn.setProperty("class", "ActionPillBtn")
        self.open_gpu_btn.setToolTip("Inspect live Chromium GPU status in a tab")
        self.open_gpu_btn.clicked.connect(
            lambda: self.open_url_requested.emit("chrome://gpu", "GPU Internals")
        )

        cl.addWidget(self.hw_accel_cb)
        cl.addWidget(self.gpu_raster_cb)
        cl.addWidget(self.smooth_scroll_cb)
        cl.addLayout(api_row)
        cl.addWidget(note)
        cl.addWidget(self.open_gpu_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

        # Downloads & Bottom Auto-Scroll Rail preferences
        ux_card, uxl = self._make_card("📥 Downloads & Auto-Scroll Rail")
        dl_row = QHBoxLayout()
        dl_lbl = QLabel("Downloads folder:", ux_card)
        self.downloads_dir_input = QLineEdit(ux_card)
        self.downloads_dir_input.setObjectName("DownloadsDirInput")
        self.downloads_browse_btn = QPushButton("Browse...", ux_card)
        self.downloads_browse_btn.setProperty("class", "FavoriteChip")
        self.downloads_browse_btn.clicked.connect(self._on_browse_downloads_dir)
        self.downloads_dir_input.editingFinished.connect(self._on_downloads_dir_edited)
        dl_row.addWidget(dl_lbl)
        dl_row.addWidget(self.downloads_dir_input, stretch=1)
        dl_row.addWidget(self.downloads_browse_btn)

        as_row = QHBoxLayout()
        self.autoscroll_enabled_cb = QCheckBox(
            "Enable Middle-Down Auto-Scroll Hover Rail",
            ux_card,
        )
        self.autoscroll_enabled_cb.setObjectName("AutoScrollEnabledCheck")
        self.autoscroll_max_speed_spin = QSpinBox(ux_card)
        self.autoscroll_max_speed_spin.setObjectName("AutoScrollMaxSpeedSpin")
        self.autoscroll_max_speed_spin.setRange(200, 4000)
        self.autoscroll_max_speed_spin.setSingleStep(100)
        self.autoscroll_max_speed_spin.setSuffix(" px/s")
        self.autoscroll_enabled_cb.toggled.connect(self._on_autoscroll_changed)
        self.autoscroll_max_speed_spin.valueChanged.connect(self._on_autoscroll_changed)
        as_row.addWidget(self.autoscroll_enabled_cb)
        as_row.addStretch(1)
        as_row.addWidget(QLabel("Max speed:", ux_card))
        as_row.addWidget(self.autoscroll_max_speed_spin)

        uxl.addLayout(dl_row)
        uxl.addLayout(as_row)
        layout.addWidget(ux_card)
        layout.addStretch(1)

        self.hw_accel_cb.toggled.connect(self._on_perf_changed)
        self.gpu_raster_cb.toggled.connect(self._on_perf_changed)
        self.smooth_scroll_cb.toggled.connect(self._on_perf_changed)
        self.graphics_api_combo.currentIndexChanged.connect(self._on_perf_changed)
        return self._wrap_scroll(inner)

    def _build_permissions_section(self) -> QWidget:
        inner = QWidget(self)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        defaults_card, dcl = self._make_card("🎙️ Default Site Permission Policies")
        form = QFormLayout()
        form.setSpacing(8)
        self.perm_default_combos: dict[PermissionType, QComboBox] = {}
        for ptype in ALL_PERMISSION_TYPES:
            combo = QComboBox(defaults_card)
            combo.setObjectName(f"PermDefault_{ptype}")
            for lbl, val in (("Ask", "ask"), ("Allow", "allow"), ("Deny", "deny")):
                combo.addItem(lbl, val)
            combo.currentIndexChanged.connect(
                lambda _idx, pt=ptype, c=combo: self._on_perm_default_changed(pt, c)
            )
            self.perm_default_combos[ptype] = combo
            form.addRow(f"{PERMISSION_EMOJIS[ptype]} {PERMISSION_LABELS[ptype]}:", combo)
        dcl.addLayout(form)
        layout.addWidget(defaults_card)

        rules_card, rcl = self._make_card("Saved Per-Origin Permissions")
        self.perm_table = QTableWidget(0, 4, rules_card)
        self.perm_table.setObjectName("SitePermissionsTable")
        self.perm_table.setHorizontalHeaderLabels(["Origin", "Permission", "Decision", "Actions"])
        self.perm_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.perm_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.perm_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.perm_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.perm_table.verticalHeader().setVisible(False)
        self.perm_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.perm_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.perm_table.setMinimumHeight(200)
        rcl.addWidget(self.perm_table)
        layout.addWidget(rules_card)
        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def _build_privacy_section(self) -> QWidget:
        inner = QWidget(self)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        # Read-Only Shield Domains
        shield_card, scl = self._make_card("🛡️ Read-Only Shield Domains")
        s_row = QHBoxLayout()
        self.shield_input = QLineEdit(shield_card)
        self.shield_input.setPlaceholderText("e.g. prod.example.com or *.portal.local")
        s_add = QPushButton("Add", shield_card)
        s_add.setProperty("class", "ActionPillBtn")
        s_add.clicked.connect(self._on_add_shield_domain)
        s_remove = QPushButton("Remove Selected", shield_card)
        s_remove.setProperty("class", "FavoriteChip")
        s_remove.clicked.connect(self._on_remove_shield_domain)
        s_row.addWidget(self.shield_input, stretch=1)
        s_row.addWidget(s_add)
        s_row.addWidget(s_remove)
        self.shield_list = QListWidget(shield_card)
        self.shield_list.setMaximumHeight(130)
        scl.addLayout(s_row)
        scl.addWidget(self.shield_list)
        layout.addWidget(shield_card)

        # Built-In Host & Ad-Blocker
        ab_card, abcl = self._make_card("🚫 Built-In Ad-Blocker")
        ab_top = QHBoxLayout()
        self.adblock_enabled_cb = QCheckBox("Enable built-in host & tracker ad-blocker", ab_card)
        self.adblock_enabled_cb.setObjectName("AdBlockEnabledToggle")
        self.adblock_enabled_cb.toggled.connect(self._on_adblock_enabled_toggled)
        self.adblock_count_label = QLabel("Loaded domains: 0", ab_card)
        self.adblock_count_label.setProperty("class", "MutedLabel")
        self.adblock_import_btn = QPushButton("Import Hosts / Blocklist .txt…", ab_card)
        self.adblock_import_btn.setProperty("class", "ActionPillBtn")
        self.adblock_import_btn.clicked.connect(self._on_import_adblock_clicked)
        ab_top.addWidget(self.adblock_enabled_cb)
        ab_top.addStretch(1)
        ab_top.addWidget(self.adblock_count_label)
        ab_top.addWidget(self.adblock_import_btn)
        abcl.addLayout(ab_top)

        ab_bp_row = QHBoxLayout()
        ab_bp_lbl = QLabel("Bypassed (paused) sites:", ab_card)
        ab_bp_lbl.setProperty("class", "MutedLabel")
        ab_bp_remove = QPushButton("Remove Selected", ab_card)
        ab_bp_remove.setProperty("class", "FavoriteChip")
        ab_bp_remove.clicked.connect(self._on_remove_adblock_bypass)
        ab_bp_row.addWidget(ab_bp_lbl)
        ab_bp_row.addStretch(1)
        ab_bp_row.addWidget(ab_bp_remove)
        self.adblock_bypass_list = QListWidget(ab_card)
        self.adblock_bypass_list.setObjectName("AdBlockBypassList")
        self.adblock_bypass_list.setMaximumHeight(110)
        abcl.addLayout(ab_bp_row)
        abcl.addWidget(self.adblock_bypass_list)
        layout.addWidget(ab_card)

        # Web Memory Exclusions
        excl_card, ecl = self._make_card("🧠 Web Memory Domain Exclusions")
        e_row = QHBoxLayout()
        self.exclusion_input = QLineEdit(excl_card)
        self.exclusion_input.setPlaceholderText("e.g. *.bank.example.com")
        e_add = QPushButton("Add", excl_card)
        e_add.setProperty("class", "ActionPillBtn")
        e_add.clicked.connect(self._on_add_exclusion)
        e_remove = QPushButton("Remove Selected", excl_card)
        e_remove.setProperty("class", "FavoriteChip")
        e_remove.clicked.connect(self._on_remove_exclusion)
        e_row.addWidget(self.exclusion_input, stretch=1)
        e_row.addWidget(e_add)
        e_row.addWidget(e_remove)
        self.exclusion_list = QListWidget(excl_card)
        self.exclusion_list.setMaximumHeight(130)
        ecl.addLayout(e_row)
        ecl.addWidget(self.exclusion_list)
        layout.addWidget(excl_card)

        # Sanitized Capture Redaction Rules
        red_card, rcl = self._make_card("📸 Sanitized Capture Redaction Rules")
        r_row = QHBoxLayout()
        self.redaction_input = QLineEdit(red_card)
        self.redaction_input.setPlaceholderText("Custom keyword to blur (e.g. ACME-SECRET)")
        r_add = QPushButton("Add Keyword", red_card)
        r_add.setProperty("class", "ActionPillBtn")
        r_add.clicked.connect(self._on_add_redaction_keyword)
        r_toggle = QPushButton("Toggle Selected", red_card)
        r_toggle.setProperty("class", "FavoriteChip")
        r_toggle.clicked.connect(self._on_toggle_redaction_rule)
        r_remove = QPushButton("Remove Selected", red_card)
        r_remove.setProperty("class", "FavoriteChip")
        r_remove.clicked.connect(self._on_remove_redaction_rule)
        r_row.addWidget(self.redaction_input, stretch=1)
        r_row.addWidget(r_add)
        r_row.addWidget(r_toggle)
        r_row.addWidget(r_remove)
        self.redaction_list = QListWidget(red_card)
        self.redaction_list.setMaximumHeight(150)
        rcl.addLayout(r_row)
        rcl.addWidget(self.redaction_list)
        layout.addWidget(red_card)
        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def _build_ai_info_section(self) -> QWidget:
        inner = QWidget(self)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        ai_card, acl = self._make_card("✨ Local AI (Ollama)")
        ep_row = QHBoxLayout()
        self.ollama_endpoint_input = QLineEdit(ai_card)
        self.ollama_endpoint_input.setObjectName("OllamaEndpointInput")
        save_ep = QPushButton("Save", ai_card)
        save_ep.setProperty("class", "ActionPillBtn")
        save_ep.clicked.connect(self._on_save_ollama_endpoint)
        self.test_ollama_btn = QPushButton("Test Connection", ai_card)
        self.test_ollama_btn.setProperty("class", "FavoriteChip")
        self.test_ollama_btn.clicked.connect(self.test_ollama_requested)
        ep_row.addWidget(QLabel("Endpoint:", ai_card))
        ep_row.addWidget(self.ollama_endpoint_input, stretch=1)
        ep_row.addWidget(save_ep)
        ep_row.addWidget(self.test_ollama_btn)

        self.ollama_status_label = QLabel("Status: Not probed yet", ai_card)
        self.ollama_status_label.setProperty("class", "MutedLabel")
        self.selection_pill_cb = QCheckBox(
            "Show floating Selection Quick-Pill when highlighting text",
            ai_card,
        )
        self.selection_pill_cb.setObjectName("SelectionQuickPillToggle")
        self.selection_pill_cb.toggled.connect(self._on_selection_pill_toggled)
        self.data_dir_label = QLabel(f"Data Directory: {self.data_dir}", ai_card)
        self.data_dir_label.setProperty("class", "MutedLabel")
        self.data_dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        acl.addLayout(ep_row)
        acl.addWidget(self.ollama_status_label)
        acl.addWidget(self.selection_pill_cb)
        acl.addWidget(self.data_dir_label)
        layout.addWidget(ai_card)

        tts_card, tcl = self._make_card("🔊 External Integrations (TTS/STT)")
        exe_row = QHBoxLayout()
        self.tts_exe_input = QLineEdit(tts_card)
        self.tts_exe_input.setObjectName("TtsExecutableInput")
        self.tts_exe_input.setPlaceholderText(
            "Path to TTS-STT.exe or TTS-STT\\.venv\\Scripts\\pythonw.exe"
        )
        self.tts_exe_input.editingFinished.connect(self._on_tts_paths_edited)
        self.tts_exe_browse_btn = QPushButton("Browse...", tts_card)
        self.tts_exe_browse_btn.setObjectName("TtsExecutableBrowseBtn")
        self.tts_exe_browse_btn.setProperty("class", "FavoriteChip")
        self.tts_exe_browse_btn.clicked.connect(self._on_browse_tts_executable)
        exe_row.addWidget(QLabel("Executable:", tts_card))
        exe_row.addWidget(self.tts_exe_input, stretch=1)
        exe_row.addWidget(self.tts_exe_browse_btn)

        script_row = QHBoxLayout()
        self.tts_script_input = QLineEdit(tts_card)
        self.tts_script_input.setObjectName("TtsScriptInput")
        self.tts_script_input.setPlaceholderText(
            "Optional main.py (leave blank for packaged TTS-STT.exe)"
        )
        self.tts_script_input.editingFinished.connect(self._on_tts_paths_edited)
        self.tts_script_browse_btn = QPushButton("Browse...", tts_card)
        self.tts_script_browse_btn.setObjectName("TtsScriptBrowseBtn")
        self.tts_script_browse_btn.setProperty("class", "FavoriteChip")
        self.tts_script_browse_btn.clicked.connect(self._on_browse_tts_script)
        script_row.addWidget(QLabel("Script:", tts_card))
        script_row.addWidget(self.tts_script_input, stretch=1)
        script_row.addWidget(self.tts_script_browse_btn)

        tts_actions = QHBoxLayout()
        self.tts_auto_detect_btn = QPushButton("Auto-Detect", tts_card)
        self.tts_auto_detect_btn.setObjectName("TtsAutoDetectBtn")
        self.tts_auto_detect_btn.setProperty("class", "FavoriteChip")
        self.tts_auto_detect_btn.clicked.connect(self._on_auto_detect_tts)
        self.tts_test_btn = QPushButton("Test Speech", tts_card)
        self.tts_test_btn.setObjectName("TtsTestSpeechBtn")
        self.tts_test_btn.setProperty("class", "ActionPillBtn")
        self.tts_test_btn.clicked.connect(self._on_test_tts_speech)
        self.tts_status_label = QLabel(
            "Uses --speak-stdin for bilingual EN/FR neural speech.",
            tts_card,
        )
        self.tts_status_label.setObjectName("TtsStatusLabel")
        self.tts_status_label.setProperty("class", "MutedLabel")
        self.tts_status_label.setWordWrap(True)
        tts_actions.addWidget(self.tts_auto_detect_btn)
        tts_actions.addWidget(self.tts_test_btn)
        tts_actions.addWidget(self.tts_status_label, stretch=1)

        tcl.addLayout(exe_row)
        tcl.addLayout(script_row)
        tcl.addLayout(tts_actions)
        layout.addWidget(tts_card)

        sc_card, scl = self._make_card("⌨️ Keyboard Shortcuts")
        self.shortcuts_table = QTableWidget(0, 3, sc_card)
        self.shortcuts_table.setObjectName("SettingsShortcutsTable")
        self.shortcuts_table.setHorizontalHeaderLabels(["Shortcut", "Action", "Description"])
        self.shortcuts_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.shortcuts_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.shortcuts_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.shortcuts_table.verticalHeader().setVisible(False)
        self.shortcuts_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.shortcuts_table.setMinimumHeight(260)
        scl.addWidget(self.shortcuts_table)
        layout.addWidget(sc_card)
        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def _build_export_section(self) -> QWidget:
        inner = QWidget(self)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        exp_card, ecl = self._make_card("📦 Backup & Export (Websites)")
        counts_row = QHBoxLayout()
        self.export_sidebar_count_lbl = QLabel("Right Sidebar Websites (0)", exp_card)
        self.export_sidebar_count_lbl.setProperty("class", "MutedLabel")
        self.export_favorites_count_lbl = QLabel("Favorite Websites (0)", exp_card)
        self.export_favorites_count_lbl.setProperty("class", "MutedLabel")
        counts_row.addWidget(self.export_sidebar_count_lbl)
        counts_row.addSpacing(18)
        counts_row.addWidget(self.export_favorites_count_lbl)
        counts_row.addStretch(1)
        ecl.addLayout(counts_row)

        btn_row_1 = QHBoxLayout()
        self.export_sidebar_json_btn = QPushButton("Export Right Sidebar (.json)", exp_card)
        self.export_sidebar_json_btn.setObjectName("ExportSidebarJsonBtn")
        self.export_sidebar_json_btn.setProperty("class", "ActionPillBtn")
        self.export_sidebar_json_btn.clicked.connect(self._on_export_sidebar_json)

        self.export_favorites_json_btn = QPushButton("Export Favorites (.json)", exp_card)
        self.export_favorites_json_btn.setObjectName("ExportFavoritesJsonBtn")
        self.export_favorites_json_btn.setProperty("class", "ActionPillBtn")
        self.export_favorites_json_btn.clicked.connect(self._on_export_favorites_json)

        btn_row_1.addWidget(self.export_sidebar_json_btn)
        btn_row_1.addWidget(self.export_favorites_json_btn)
        btn_row_1.addStretch(1)
        ecl.addLayout(btn_row_1)

        btn_row_2 = QHBoxLayout()
        self.export_favorites_html_btn = QPushButton("Export Favorites (.html)", exp_card)
        self.export_favorites_html_btn.setObjectName("ExportFavoritesHtmlBtn")
        self.export_favorites_html_btn.setProperty("class", "FavoriteChip")
        self.export_favorites_html_btn.clicked.connect(self._on_export_favorites_html)

        self.export_all_links_json_btn = QPushButton("Export All Links (.json)", exp_card)
        self.export_all_links_json_btn.setObjectName("ExportAllLinksJsonBtn")
        self.export_all_links_json_btn.setProperty("class", "FavoriteChip")
        self.export_all_links_json_btn.clicked.connect(self._on_export_all_links_json)

        btn_row_2.addWidget(self.export_favorites_html_btn)
        btn_row_2.addWidget(self.export_all_links_json_btn)
        btn_row_2.addStretch(1)
        ecl.addLayout(btn_row_2)

        import_header = QLabel("Import Websites & Bookmarks", exp_card)
        import_header.setProperty("class", "MutedLabel")
        ecl.addWidget(import_header)

        import_row = QHBoxLayout()
        import_target_lbl = QLabel("Favorites target:", exp_card)
        self.import_target_combo = QComboBox(exp_card)
        self.import_target_combo.setObjectName("ImportTargetCombo")
        for label, value in (
            ("Auto-match Workspaces (fallback Global)", "auto"),
            ("Global Favorites", "global"),
            ("Active Workspace", "active_workspace"),
        ):
            self.import_target_combo.addItem(label, value)

        self.import_bowser_json_btn = QPushButton("Import Bowser Backup (.json)", exp_card)
        self.import_bowser_json_btn.setObjectName("ImportBowserJsonBtn")
        self.import_bowser_json_btn.setProperty("class", "ActionPillBtn")
        self.import_bowser_json_btn.clicked.connect(self._on_import_bowser_json)

        self.import_bookmarks_btn = QPushButton(
            "Import Bookmarks (.html / Edge-Chrome)",
            exp_card,
        )
        self.import_bookmarks_btn.setObjectName("ImportBookmarksBtn")
        self.import_bookmarks_btn.setProperty("class", "FavoriteChip")
        self.import_bookmarks_btn.clicked.connect(self._on_import_bookmarks)

        import_row.addWidget(import_target_lbl)
        import_row.addWidget(self.import_target_combo)
        import_row.addWidget(self.import_bowser_json_btn)
        import_row.addWidget(self.import_bookmarks_btn)
        import_row.addStretch(1)
        ecl.addLayout(import_row)

        self.export_status_label = QLabel(
            "Exports omit local favicon file paths so backups stay portable. "
            "Imports skip duplicates and non-HTTP(S) URLs automatically.",
            exp_card,
        )
        self.export_status_label.setObjectName("ExportStatusLabel")
        self.export_status_label.setProperty("class", "MutedLabel")
        self.export_status_label.setWordWrap(True)
        ecl.addWidget(self.export_status_label)

        layout.addWidget(exp_card)
        layout.addStretch(1)
        return self._wrap_scroll(inner)

    def refresh_export_counts(self) -> None:
        if self.browser_service is None:
            self.export_sidebar_count_lbl.setText("Right Sidebar Websites (0)")
            self.export_favorites_count_lbl.setText("Favorite Websites (0)")
            return
        side_count = len(self.browser_service.list_side_apps())
        fav_count = len(self.browser_service.list_all_favorites())
        self.export_sidebar_count_lbl.setText(f"Right Sidebar Websites ({side_count})")
        self.export_favorites_count_lbl.setText(f"Favorite Websites ({fav_count})")

    def _choose_save_path(self, title: str, default_name: str, file_filter: str) -> str:
        chosen, _selected = QFileDialog.getSaveFileName(self, title, default_name, file_filter)
        return chosen

    def _choose_open_path(self, title: str, file_filter: str) -> str:
        chosen, _selected = QFileDialog.getOpenFileName(self, title, "", file_filter)
        return chosen

    def _run_export(self, kind: str) -> None:
        if self.browser_service is None:
            self.export_status_label.setText("Export unavailable: browser service not configured.")
            return
        today = date.today().isoformat()
        specs = {
            "sidebar_json": (
                "Export Right Sidebar Websites",
                f"bowser-sidebar-websites-{today}.json",
                "JSON Files (*.json);;All Files (*)",
            ),
            "favorites_json": (
                "Export Favorite Websites (JSON)",
                f"bowser-favorites-{today}.json",
                "JSON Files (*.json);;All Files (*)",
            ),
            "favorites_html": (
                "Export Favorite Websites (Netscape HTML)",
                f"bowser-favorites-{today}.html",
                "HTML Bookmarks (*.html);;All Files (*)",
            ),
            "all_json": (
                "Export All Saved Links (JSON)",
                f"bowser-links-backup-{today}.json",
                "JSON Files (*.json);;All Files (*)",
            ),
        }
        title, default_name, file_filter = specs[kind]
        chosen = self._choose_save_path(title, default_name, file_filter)
        if not chosen:
            return
        target = Path(chosen)
        try:
            if kind == "sidebar_json":
                count = self.browser_service.export_side_apps_json(target)
                msg = f"Exported {count} Right Sidebar website(s) to {target.name}"
            elif kind == "favorites_json":
                count = self.browser_service.export_favorites_json(target)
                msg = f"Exported {count} favorite(s) to {target.name}"
            elif kind == "favorites_html":
                count = self.browser_service.export_favorites_html(target)
                msg = f"Exported {count} favorite(s) to {target.name}"
            else:
                side_cnt, fav_cnt = self.browser_service.export_all_links_json(target)
                msg = f"Exported {side_cnt} Right Sidebar + {fav_cnt} favorite(s) to {target.name}"
        except OSError as exc:
            self.export_status_label.setText(f"Export failed: {exc}")
            return
        self.refresh_export_counts()
        self.export_status_label.setText(msg)
        self.export_completed.emit(msg)

    def _run_import(self, title: str, file_filter: str) -> None:
        if self.browser_service is None:
            self.export_status_label.setText("Import unavailable: browser service not configured.")
            return
        chosen = self._choose_open_path(title, file_filter)
        if not chosen:
            return
        target_mode = str(self.import_target_combo.currentData() or "auto")
        active_ws_id = (
            self._active_workspace_provider()
            if self._active_workspace_provider is not None
            else None
        )
        try:
            summary = self.browser_service.import_links_from_file(
                Path(chosen),
                favorite_target=target_mode,
                active_workspace_id=active_ws_id,
            )
        except (OSError, ValueError) as exc:
            self.export_status_label.setText(f"Import failed: {exc}")
            return

        total_dupes = summary.skipped_side_apps + summary.skipped_favorites
        details: list[str] = []
        if total_dupes:
            details.append(f"{total_dupes} duplicate{'s' if total_dupes != 1 else ''} skipped")
        if summary.skipped_invalid:
            details.append(f"{summary.skipped_invalid} invalid skipped")
        suffix = f" ({', '.join(details)})" if details else ""
        msg = (
            f"Imported {summary.imported_side_apps} sidebar "
            f"site{'s' if summary.imported_side_apps != 1 else ''}, "
            f"{summary.imported_favorites} "
            f"favorite{'s' if summary.imported_favorites != 1 else ''}{suffix}"
        )
        self.refresh_export_counts()
        self.export_status_label.setText(msg)
        self.links_imported.emit(msg)

    def _on_import_bowser_json(self) -> None:
        self._run_import(
            "Import Bowser Backup (.json)",
            "JSON Files (*.json);;All Files (*)",
        )

    def _on_import_bookmarks(self) -> None:
        self._run_import(
            "Import Bookmarks (.html / Edge-Chrome)",
            "Bookmarks (*.html *.htm *.json Bookmarks);;All Files (*)",
        )

    def _on_export_sidebar_json(self) -> None:
        self._run_export("sidebar_json")

    def _on_export_favorites_json(self) -> None:
        self._run_export("favorites_json")

    def _on_export_favorites_html(self) -> None:
        self._run_export("favorites_html")

    def _on_export_all_links_json(self) -> None:
        self._run_export("all_json")

    # ------------------------------------------------------------------
    # Refresh & Event Handlers
    # ------------------------------------------------------------------

    def _on_nav_changed(self, row: int) -> None:
        if 0 <= row < self.section_stack.count():
            self.section_stack.setCurrentIndex(row)

    def refresh(self) -> None:
        """Reload all 4 settings sections from services."""
        self._loading = True
        try:
            perf = self.settings_service.get_performance()
            self.hw_accel_cb.setChecked(perf.hardware_acceleration)
            self.gpu_raster_cb.setChecked(perf.gpu_rasterization)
            self.smooth_scroll_cb.setChecked(perf.smooth_scrolling)
            idx = self.graphics_api_combo.findData(perf.graphics_api)
            self.graphics_api_combo.setCurrentIndex(max(0, idx))

            self.downloads_dir_input.setText(str(self.settings_service.get_downloads_dir()))
            self.autoscroll_enabled_cb.setChecked(self.settings_service.get_autoscroll_enabled())
            self.autoscroll_max_speed_spin.setValue(
                int(round(self.settings_service.get_autoscroll_max_speed()))
            )

            defaults = self.settings_service.get_all_permission_defaults()
            for ptype, combo in self.perm_default_combos.items():
                p_idx = combo.findData(defaults[ptype])
                combo.setCurrentIndex(max(0, p_idx))

            self.refresh_permissions_table()
            self.refresh_privacy_lists()
            self.ollama_endpoint_input.setText(self.settings_service.get_ollama_endpoint())
            self.tts_exe_input.setText(self.settings_service.get_tts_executable_path())
            self.tts_script_input.setText(self.settings_service.get_tts_script_path())
            self.selection_pill_cb.setChecked(
                self.settings_service.get_selection_quick_pill_enabled()
            )
            self.data_dir_label.setText(f"Data Directory: {self.data_dir}")
            self._populate_shortcuts_table()
            self.refresh_export_counts()
        finally:
            self._loading = False

    def refresh_permissions_table(self) -> None:
        rules = self.permissions_service.list_rules()
        self.perm_table.setRowCount(len(rules))
        for row_idx, rule in enumerate(rules):
            self.perm_table.setItem(row_idx, 0, QTableWidgetItem(rule.origin))
            label = f"{PERMISSION_EMOJIS.get(rule.permission_type, '')} {PERMISSION_LABELS.get(rule.permission_type, rule.permission_type)}"
            self.perm_table.setItem(row_idx, 1, QTableWidgetItem(label))
            self.perm_table.setItem(row_idx, 2, QTableWidgetItem(rule.decision.title()))

            actions = QWidget(self.perm_table)
            h = QHBoxLayout(actions)
            h.setContentsMargins(2, 2, 2, 2)
            h.setSpacing(4)
            allow_btn = QPushButton("Allow", actions)
            allow_btn.setProperty("class", "FavoriteChip")
            deny_btn = QPushButton("Deny", actions)
            deny_btn.setProperty("class", "FavoriteChip")
            rem_btn = QPushButton("Remove", actions)
            rem_btn.setProperty("class", "FavoriteChip")
            allow_btn.clicked.connect(
                lambda _c=False, o=rule.origin, pt=rule.permission_type: self._set_rule_decision(
                    o, pt, "allow"
                )
            )
            deny_btn.clicked.connect(
                lambda _c=False, o=rule.origin, pt=rule.permission_type: self._set_rule_decision(
                    o, pt, "deny"
                )
            )
            rem_btn.clicked.connect(
                lambda _c=False, rid=rule.id: self._remove_permission_rule(rid)
            )
            h.addWidget(allow_btn)
            h.addWidget(deny_btn)
            h.addWidget(rem_btn)
            self.perm_table.setCellWidget(row_idx, 3, actions)

    def refresh_privacy_lists(self) -> None:
        self.shield_list.clear()
        for rule in self.shield_service.list_rules():
            if rule.rule_kind == "shield":
                self.shield_list.addItem(rule.domain_pattern)

        prev_loading = self._loading
        self._loading = True
        try:
            self.adblock_enabled_cb.setChecked(self.shield_service.is_adblock_enabled())
        finally:
            self._loading = prev_loading
        self.adblock_count_label.setText(
            f"Loaded domains: {self.shield_service.count_adblock_domains()}"
        )
        self.adblock_bypass_list.clear()
        for bypass_host in self.shield_service.list_adblock_bypasses():
            self.adblock_bypass_list.addItem(bypass_host)

        self.exclusion_list.clear()
        self._exclusion_ids: list[int] = []
        for excl in self.web_memory_service.repo.list_exclusions():
            self.exclusion_list.addItem(f"{excl.domain_pattern} — {excl.reason}")
            self._exclusion_ids.append(excl.id)

        self.redaction_list.clear()
        self._redaction_ids: list[int] = []
        self._redaction_states: list[bool] = []
        for rrule in self.capture_service.redaction_repo.list_rules(enabled_only=False):
            state = "ON" if rrule.enabled else "OFF"
            kind = "regex" if rrule.is_regex else "keyword"
            self.redaction_list.addItem(f"[{state}] {rrule.name} ({kind}): {rrule.pattern}")
            self._redaction_ids.append(rrule.id)
            self._redaction_states.append(rrule.enabled)

    def _populate_shortcuts_table(self) -> None:
        bindings = self.shortcut_registry.list_bindings()
        self.shortcuts_table.setRowCount(len(bindings))
        for row_idx, binding in enumerate(bindings):
            self.shortcuts_table.setItem(row_idx, 0, QTableWidgetItem(binding.chord.display()))
            self.shortcuts_table.setItem(row_idx, 1, QTableWidgetItem(binding.action))
            self.shortcuts_table.setItem(row_idx, 2, QTableWidgetItem(binding.description))

    def set_ollama_status(self, online: bool, models: list[str] | tuple[str, ...] = ()) -> None:
        if online:
            model_txt = ", ".join(models[:4]) if models else "connected"
            self.ollama_status_label.setText(f"Status: Online ({model_txt})")
        else:
            self.ollama_status_label.setText("Status: Offline (Ollama not reachable)")

    def _on_perf_changed(self) -> None:
        if self._loading:
            return
        api = str(self.graphics_api_combo.currentData() or "auto")
        self.settings_service.save_performance(
            PerformanceSettings(
                hardware_acceleration=self.hw_accel_cb.isChecked(),
                gpu_rasterization=self.gpu_raster_cb.isChecked(),
                smooth_scrolling=self.smooth_scroll_cb.isChecked(),
                graphics_api=api,
            )
        )
        self.runtime_settings_changed.emit()

    def _on_perm_default_changed(self, perm_type: PermissionType, combo: QComboBox) -> None:
        if self._loading:
            return
        policy = str(combo.currentData() or "ask")
        self.settings_service.set_permission_default(perm_type, policy)  # type: ignore[arg-type]
        self.runtime_settings_changed.emit()

    def _set_rule_decision(
        self,
        origin: str,
        perm_type: PermissionType,
        decision: str,
    ) -> None:
        self.permissions_service.set_rule(origin, perm_type, decision)  # type: ignore[arg-type]
        self.refresh_permissions_table()

    def _remove_permission_rule(self, rule_id: int) -> None:
        self.permissions_service.remove_rule(rule_id)
        self.refresh_permissions_table()

    def _on_add_shield_domain(self) -> None:
        domain = self.shield_input.text().strip()
        if domain:
            self.shield_service.shield_domain(domain)
            self.shield_input.clear()
            self.refresh_privacy_lists()

    def _on_remove_shield_domain(self) -> None:
        item = self.shield_list.currentItem()
        if item is not None:
            self.shield_service.unshield_domain(item.text())
            self.refresh_privacy_lists()

    def _on_adblock_enabled_toggled(self) -> None:
        if self._loading:
            return
        self.shield_service.set_adblock_enabled(self.adblock_enabled_cb.isChecked())
        self.runtime_settings_changed.emit()

    def import_adblock_file_path(self, file_path: str | Path) -> int:
        """Import a hosts/blocklist text file and refresh the privacy UI."""
        inserted = self.shield_service.import_adblock_file(Path(file_path))
        self.refresh_privacy_lists()
        self.runtime_settings_changed.emit()
        return inserted

    def _on_import_adblock_clicked(self) -> None:
        chosen, _filter = QFileDialog.getOpenFileName(
            self,
            "Import Hosts / Blocklist File",
            "",
            "Text Files (*.txt);;All Files (*)",
        )
        if chosen:
            self.import_adblock_file_path(chosen)

    def _on_remove_adblock_bypass(self) -> None:
        item = self.adblock_bypass_list.currentItem()
        if item is not None:
            self.shield_service.remove_adblock_bypass(item.text())
            self.refresh_privacy_lists()
            self.runtime_settings_changed.emit()

    def _on_add_exclusion(self) -> None:
        pattern = self.exclusion_input.text().strip()
        if pattern:
            self.web_memory_service.repo.add_exclusion(pattern, "User exclusion")
            self.exclusion_input.clear()
            self.refresh_privacy_lists()

    def _on_remove_exclusion(self) -> None:
        row = self.exclusion_list.currentRow()
        if 0 <= row < len(self._exclusion_ids):
            self.web_memory_service.repo.delete_exclusion(self._exclusion_ids[row])
            self.refresh_privacy_lists()

    def _on_add_redaction_keyword(self) -> None:
        kw = self.redaction_input.text().strip()
        if kw:
            self.capture_service.redaction_repo.add_keyword(kw)
            self.redaction_input.clear()
            self.refresh_privacy_lists()

    def _on_toggle_redaction_rule(self) -> None:
        row = self.redaction_list.currentRow()
        if 0 <= row < len(self._redaction_ids):
            self.capture_service.redaction_repo.set_enabled(
                self._redaction_ids[row],
                not self._redaction_states[row],
            )
            self.refresh_privacy_lists()

    def _on_remove_redaction_rule(self) -> None:
        row = self.redaction_list.currentRow()
        if 0 <= row < len(self._redaction_ids):
            self.capture_service.redaction_repo.delete_rule(self._redaction_ids[row])
            self.refresh_privacy_lists()

    def _on_save_ollama_endpoint(self) -> None:
        saved = self.settings_service.set_ollama_endpoint(self.ollama_endpoint_input.text())
        self.ollama_endpoint_input.setText(saved)
        if self.ollama_client is not None:
            self.ollama_client.base_url = saved

    def _persist_tts_paths(self, executable_path: str, script_path: str) -> None:
        if self.tts_bridge_service is not None:
            cfg = self.tts_bridge_service.save_config(executable_path, script_path)
            self.tts_exe_input.setText(cfg.executable_path)
            self.tts_script_input.setText(cfg.script_path)
        else:
            exe = self.settings_service.set_tts_executable_path(executable_path)
            script = self.settings_service.set_tts_script_path(script_path)
            self.tts_exe_input.setText(exe)
            self.tts_script_input.setText(script)

    def _on_tts_paths_edited(self) -> None:
        if self._loading:
            return
        self._persist_tts_paths(self.tts_exe_input.text(), self.tts_script_input.text())

    def _on_browse_tts_executable(self) -> None:
        chosen = self._choose_open_path(
            "Select TTS/STT Executable",
            "Executables (*.exe);;All Files (*)",
        )
        if not chosen:
            return
        self._persist_tts_paths(chosen, self.tts_script_input.text())
        self.tts_status_label.setText(f"Saved executable: {Path(chosen).name}")

    def _on_browse_tts_script(self) -> None:
        chosen = self._choose_open_path(
            "Select TTS/STT Entry Script (Optional)",
            "Python Scripts (*.py);;All Files (*)",
        )
        if not chosen:
            return
        self._persist_tts_paths(self.tts_exe_input.text(), chosen)
        self.tts_status_label.setText(f"Saved script: {Path(chosen).name}")

    def _on_auto_detect_tts(self) -> None:
        if self.tts_bridge_service is None:
            self.tts_status_label.setText("TTS/STT bridge is not configured.")
            return
        detected = self.tts_bridge_service.auto_detect_config()
        if detected is None:
            msg = "No local TTS/STT install detected. Browse manually."
            self.tts_status_label.setText(msg)
            self.tts_feedback.emit(msg, False)
            return
        self._persist_tts_paths(detected.executable_path, detected.script_path)
        msg = f"Detected TTS/STT: {Path(detected.executable_path).name}"
        self.tts_status_label.setText(msg)
        self.tts_feedback.emit(msg, True)

    def _on_test_tts_speech(self) -> None:
        self._persist_tts_paths(self.tts_exe_input.text(), self.tts_script_input.text())
        if self.tts_bridge_service is None:
            self.tts_status_label.setText("TTS/STT bridge is not configured.")
            return
        result = self.tts_bridge_service.speak_text(DEFAULT_TTS_TEST_PHRASE)
        self.tts_status_label.setText(result.message)
        self.tts_feedback.emit(result.message, result.ok)

    def _on_browse_downloads_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Downloads Folder",
            self.downloads_dir_input.text() or str(self.settings_service.get_downloads_dir()),
        )
        if chosen:
            saved = self.settings_service.set_downloads_dir(chosen)
            self.downloads_dir_input.setText(str(saved))

    def _on_downloads_dir_edited(self) -> None:
        if self._loading:
            return
        saved = self.settings_service.set_downloads_dir(self.downloads_dir_input.text())
        self.downloads_dir_input.setText(str(saved))

    def _on_autoscroll_changed(self) -> None:
        if self._loading:
            return
        self.settings_service.set_autoscroll_enabled(self.autoscroll_enabled_cb.isChecked())
        self.settings_service.set_autoscroll_max_speed(float(self.autoscroll_max_speed_spin.value()))
        self.runtime_settings_changed.emit()

    def _on_selection_pill_toggled(self) -> None:
        if self._loading:
            return
        self.settings_service.set_selection_quick_pill_enabled(
            self.selection_pill_cb.isChecked()
        )
        self.runtime_settings_changed.emit()
