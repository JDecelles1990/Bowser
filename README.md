# Bowser

Local-first, chromeless Windows 11 desktop browser built with Python 3.11+, PySide6 (`QtWebEngineWidgets` + `QtWebEngineCore`), and SQLite (`WAL` + `FTS5`) in a **Dark Neon Glass** aesthetic.

## Running Bowser

```powershell
# Live browser (stores runtime DB and profiles under %APPDATA%\Bowser\)
.\.venv\Scripts\python.exe -m src.main

# Live browser with isolated data directory
.\.venv\Scripts\python.exe -m src.main --data-dir "$env:TEMP\bowser_smoke"

# Chromium-free UI preview (opens directly on Overview Page in an isolated temp dir)
.\.venv\Scripts\python.exe -m src.ui.overview_preview
```

## Verification Gate (Offscreen Tests)

```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\pytest.exe -q
```

## Keyboard Shortcuts

All hotkeys are routed through a single `QApplication`-level event filter (`src/ui/shortcut_filter.py`) backed by `src/core/shortcuts.py`. Windows `AltGr` (`Ctrl+Alt` + printable character / `GroupSwitchModifier`) is guarded so international characters never trigger browser shortcuts.

### Tier 1 — Navigation, Tabs & Overlays

| Shortcut | Action | Description |
| --- | --- | --- |
| `Ctrl+L` | `focus_url_bar` | Open Spotlight URL bar |
| `Ctrl+T` | `new_tab` | Open a new tab in active workspace |
| `Ctrl+W` | `close_tab` | Close the active tab |
| `Ctrl+Shift+T` | `reopen_closed_tab` | Reopen last closed tab |
| `Ctrl+R` | `reload_active_tab` | Reload active tab |
| `Alt+Left` | `nav_back` | Navigate back |
| `Alt+Right` | `nav_forward` | Navigate forward |
| `Ctrl+Tab` | `next_tab` | Cycle to next tab |
| `Ctrl+Shift+Tab` | `prev_tab` | Cycle to previous tab |
| `Ctrl+1` .. `Ctrl+9` | `jump_tab_1` .. `jump_tab_9` | Jump to tab 1..9 |
| `Alt+O` | `toggle_overview` | Toggle Workspaces & Tabs Overview |
| `Esc` | `dismiss_overlay` | Close Spotlight or return from Overview |

### Tier 2 — Workspaces, Side Pane, Split View & Ephemeral Tasks

| Shortcut | Action | Description |
| --- | --- | --- |
| `Alt+1` .. `Alt+9` | `switch_workspace_1` .. `switch_workspace_9` | Switch to workspace 1..9 |
| `Alt+N` | `new_ephemeral_workspace` | Create new ephemeral task workspace |
| `Alt+R` | `toggle_side_pane` | Toggle Right Side-App Pane |
| `Alt+S` | `toggle_split_view` | Toggle Split View |
| `Alt+H` | `hibernate_workspace` | Hibernate active workspace |

### Tier 3 — Pass-Through & Power-User Subsystems

| Shortcut | Action | Description |
| --- | --- | --- |
| `Ctrl+Alt+P` | `toggle_passthrough` | Toggle Pass-Through mode (suspends all other Bowser shortcuts) |
| `Ctrl+Alt+R` | `toggle_read_only_shield` | Toggle Read-Only Shield for active domain |
| `Ctrl+Alt+M` | `toggle_web_memory` | Toggle Hybrid Web Memory Drawer |
| `Ctrl+Alt+I` | `toggle_ai_popover` | Toggle Local Ollama AI Micro-Skills Popover |
| `Ctrl+Alt+S` | `capture_sanitized_evidence` | Capture sanitized 85% JPEG evidence screenshot |
| `Ctrl+Alt+K` | `toggle_command_palette` | Open Unified Command Palette |
| `Alt+F8` | `toggle_window_visibility` | Global hotkey to show or minimize Bowser to the `🔥` system tray |

### Hands-Off Protected Keys

Bowser explicitly refuses to bind or intercept: `Ctrl+K`, `Ctrl+Space`, `Alt+Space`, `Alt+D`, `F8`, `F9`, `Ctrl+Shift+Space`, and `Ctrl+Alt+0`..`Ctrl+Alt+9`.

## System Tray & Windows Startup

- Bowser runs a `🔥` system tray icon (`BowserTrayIcon`) so closing the window minimizes it to the tray; use `Alt+F8` globally (or click the tray icon) to show/hide Bowser, or choose **Quit Bowser** from the tray menu to exit completely.
- Toggle **Start at Windows Startup** from the tray menu or Command Palette (`>Toggle Start at Windows Startup`), or pass `--minimized` at login.

## Building & Packaging (Windows `--onedir`)

```powershell
# Install PyInstaller into .venv (first time) and build dist\Bowser\Bowser.exe
.\build.ps1 -InstallPyInstaller

# Subsequent clean builds
.\build.ps1 -Clean
```

## Compiled EXE Smoke Test

```powershell
# Runs dist\Bowser\Bowser.exe --smoke-test against %TEMP%\Bowser_SmokeTest
.\scripts\smoke-test-exe.ps1
```
