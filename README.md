# Bowser 🔥

<p align="center">
  <strong>Local-first, chromeless Windows 11 desktop browser in a Dark Neon Glass aesthetic.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-00E5FF?style=flat-square&logo=python&logoColor=white&labelColor=0B0E17" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/PySide6-QtWebEngine-41CD52?style=flat-square&logo=qt&logoColor=white&labelColor=0B0E17" alt="PySide6 QtWebEngine" />
  <img src="https://img.shields.io/badge/SQLite-WAL%20%2B%20FTS5-A855F7?style=flat-square&logo=sqlite&logoColor=white&labelColor=0B0E17" alt="SQLite WAL + FTS5" />
  <img src="https://img.shields.io/badge/Windows-11-38BDF8?style=flat-square&logo=windows&logoColor=white&labelColor=0B0E17" alt="Windows 11" />
  <img src="https://img.shields.io/badge/Local--First-Privacy%20%26%20Ollama-22C55E?style=flat-square&labelColor=0B0E17" alt="Local-First" />
</p>

<p align="center">
  <img src="docs/screenshots/hero.png" alt="Bowser Focus Canvas with Top Glass Pill and Paired Right Side Panel" width="100%" />
</p>

<p align="center">
  <em>Focus Canvas displaying a live Chromium page alongside the hover-revealed Top Glass Pill, docked Mobile Side Panel, and persistently accessible Right Sidebar Rail.</em>
</p>

Local-first, chromeless Windows 11 desktop browser built with Python 3.11+, PySide6 (`QtWebEngineWidgets` + `QtWebEngineCore`), and SQLite (`WAL` + `FTS5`) in a **Dark Neon Glass** aesthetic.

## Screenshots

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/overview.png" alt="Workspaces and Tabs Overview" width="100%" />
      <br />
      <b>Workspaces &amp; Tabs Overview (<code>Alt+O</code>)</b>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/spotlight_favorites.png" alt="Spotlight URL Bar and Pinned Favorites" width="100%" />
      <br />
      <b>Spotlight URL Bar &amp; Pinned Favorites (<code>Ctrl+L</code>)</b>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/left_tab_rail.png" alt="Left-Edge Hover Tab Rail and Preview Card" width="100%" />
      <br />
      <b>Left-Edge Hover Tab Rail &amp; Preview Card</b>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/ai_selection_popover.png" alt="Selection Quick-Pill and Local Ollama AI Popover" width="100%" />
      <br />
      <b>Selection Quick-Pill &amp; Local Ollama AI Popover</b>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/bubble_hover_card.png" alt="Floating Favicon Bubble and Hover Card" width="100%" />
      <br />
      <b>Floating Favicon Bubble (<code>Alt+B</code>) &amp; Hover Card</b>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/settings_page.png" alt="Native Dark Neon Glass Settings Page" width="100%" />
      <br />
      <b>Native Dark Neon Glass Settings (<code>Ctrl+,</code>)</b>
    </td>
  </tr>
</table>

> Regenerate all showcase screenshots locally against an isolated temp profile and localhost demo server with:
> `.\.venv\Scripts\python.exe scripts\capture_screenshots.py`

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
| `Ctrl+L`, `Alt+D`, `F6` | `focus_url_bar` | Open Spotlight URL bar (select-all) |
| `Ctrl+T` | `new_tab` | Duplicate current tab & focus URL bar |
| `Ctrl+W`, `Ctrl+F4` | `close_tab` | Close the active tab |
| `Ctrl+Shift+T` | `reopen_closed_tab` | Reopen last closed tab |
| `Ctrl+R`, `F5` | `reload_active_tab` | Reload active tab |
| `Ctrl+Shift+R`, `Ctrl+F5` | `hard_reload_active_tab` | Hard reload bypassing cache |
| `Alt+Left` | `nav_back` | Navigate back (also mouse Back button) |
| `Alt+Right` | `nav_forward` | Navigate forward (also mouse Forward button) |
| `Ctrl+Tab`, `Ctrl+PageDown` | `next_tab` | Cycle to next tab |
| `Ctrl+Shift+Tab`, `Ctrl+PageUp` | `prev_tab` | Cycle to previous tab |
| `Ctrl+1` .. `Ctrl+8` | `jump_tab_1` .. `jump_tab_8` | Jump to tab 1..8 |
| `Ctrl+9` | `jump_tab_9` | Jump to last tab in active workspace |
| `Ctrl+F` | `open_find_bar` | Open floating find-in-page bar |
| `F3` | `find_next` | Find next match |
| `Shift+F3` | `find_prev` | Find previous match |
| `Ctrl+=`, `Ctrl++` | `zoom_in` | Zoom in (+10%) |
| `Ctrl+-` | `zoom_out` | Zoom out (-10%) |
| `Ctrl+0` | `reset_zoom` | Reset zoom to 100% |
| `Ctrl+D` | `bookmark_current_page` | Pin current page to workspace favorites |
| `Ctrl+H` | `toggle_web_memory` | Open Web Memory / History drawer |
| `Ctrl+J` | `toggle_downloads` | Toggle Downloads drawer |
| `Alt+O`, `Ctrl+Shift+O` | `toggle_overview` | Toggle Workspaces & Tabs Overview |
| `F11` | `toggle_fullscreen` | Toggle fullscreen mode |
| `F12` | `toggle_devtools` | Toggle Developer Tools window |
| `Ctrl+P` | `print_to_pdf` | Print active page to PDF in Downloads |
| `Ctrl+,` | `open_settings` | Open Bowser Settings page |
| `Esc` | `dismiss_overlay` | Dismiss banner/find/overlay or return to Focus Canvas |

### Tier 2 — Workspaces, Side Pane, Split View & Ephemeral Tasks

| Shortcut | Action | Description |
| --- | --- | --- |
| `Alt+1` .. `Alt+9` | `switch_workspace_1` .. `switch_workspace_9` | Switch to workspace 1..9 |
| `Alt+N` | `new_ephemeral_workspace` | Create new ephemeral task workspace |
| `Alt+R` | `toggle_side_pane` | Toggle Right Side-App Pane |
| `Alt+S` | `toggle_split_view` | Toggle Split View |
| `Alt+H` | `hibernate_workspace` | Hibernate active workspace |
| `Alt+M` | `toggle_mute_active_tab` | Mute or unmute active tab |
| `Alt+Shift+M` | `mute_background_tabs` | Mute all other open audible tabs |
| `Alt+B` | `toggle_bubble_mode` | Collapse single-tab window to floating favicon bubble |
| `Alt+Shift+D` | `detach_active_tab` | Detach active tab into a new window |

### Tier 3 — Pass-Through & Power-User Subsystems

| Shortcut | Action | Description |
| --- | --- | --- |
| `Ctrl+Alt+P` | `toggle_passthrough` | Toggle Pass-Through mode (suspends all other Bowser shortcuts) |
| `Ctrl+Alt+R` | `toggle_read_only_shield` | Toggle Read-Only Shield for active domain |
| `Ctrl+Alt+M` | `toggle_web_memory` | Toggle Hybrid Web Memory Drawer |
| `Ctrl+Alt+I` | `toggle_ai_popover` | Toggle Local Ollama AI Popover (Selection-Aware) |
| `Ctrl+Alt+G` | `search_selection_google_side_panel` | Search highlighted text on Google in Right Side Panel |
| `Ctrl+Alt+T` | `read_selection_aloud` | Read highlighted text aloud in external TTS/STT overlay |
| `Ctrl+Alt+E` | `open_in_system_browser` | Open active URL in system default browser |
| `Ctrl+Alt+S` | `capture_sanitized_evidence` | Capture sanitized 85% JPEG evidence screenshot |
| `Ctrl+Alt+K` | `toggle_command_palette` | Open Unified Command Palette |
| `Alt+F8` | `toggle_window_visibility` | Global hotkey to show or minimize Bowser to the `🔥` system tray |

### Hands-Off Protected Keys

Bowser explicitly refuses to bind or intercept: `Ctrl+K`, `Ctrl+Space`, `Alt+Space`, `F8`, `F9`, `Ctrl+Shift+Space`, and `Ctrl+Alt+0`..`Ctrl+Alt+9`.

## Left Tab Rail & Preview Cards

- In Focus Canvas mode, hover the **middle-left edge** (`x <= 6px`, middle 25% of height, marked by the glowing accent nub) for 220 ms to reveal the floating **Left Tab Rail** showing open tabs in the active workspace as icon tiles (cached favicons with deterministic neon monogram fallbacks).
- Hover any tab tile for 100 ms to open a floating **Tab Preview Card** displaying a `320×180` website thumbnail (or a neon placeholder), elided title, elided URL with full-URL tooltip, and compact `📋` Copy Link / `×` Close Tab actions. Left-clicking a tile switches to that tab and collapses the rail; middle-clicking a tile closes the tab.
- The middle-left hotspot band is exempted from the frameless left-edge resize grip so hover detection works reliably; window resizing remains available above/below the band and at corners.
- **Privacy rule:** Thumbnails and favicons for persistent, non-excluded websites are stored under `<data_dir>/thumbnails/` and `<data_dir>/favicons/` and removed automatically when tabs close or orphaned files are purged at startup. Disposable **ephemeral workspaces** and URLs matching `memory_exclusions` (login/auth/SSO/vault/loopback) stay **strictly in memory** and are never written to disk.

## Downloads & Bottom Auto-Scroll Rail

- Press `Ctrl+J` (or click `📥` on the Top Glass Pill) to open the **Downloads Drawer** with live progress bars, speed readout, pause/resume/cancel, open/reveal in folder, copy URL, and clear completed. Downloads from disposable **ephemeral workspaces** still save to disk but never write history rows to SQLite.
- In Focus Canvas mode, hover the **middle-down edge** (middle 30% width, bottom `6px` rim) for `180ms` to reveal the click-through **Bottom Auto-Scroll Hover Rail**. Scroll speed scales quadratically with proximity to the bottom edge (with a `6px` top deadband) and stops immediately (`0ms`) when the cursor leaves the rail or window. Customize the downloads folder and auto-scroll toggle/max speed in **Settings (`Ctrl+,`)**.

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
