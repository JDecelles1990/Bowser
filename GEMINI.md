# GEMINI.md — Bowser Workspace Guardrails

## 1. Project Scope & Stack
- **App Name:** Bowser🔥
- **Writable Root:** `C:\Dev\Bowser\`
- **Stack:** Python 3.11+ (repo-local `.venv`), PySide6 (`QtWebEngineWidgets` + `QtWebEngineCore`), SQLite (`WAL` + `FTS5`), `pytest`
- **Design Language:** Frameless Dark Neon Glass (obsidian translucent glass surfaces, glowing 2 px active-workspace border, restrained neon accents, compact emoji-only toolbars with tooltips).
- **Architecture:** Local-first, chromeless Windows 11 desktop browser with Focus Canvas mode, native PySide6 Workspaces & Tabs Overview Page, Top-Center Hover Pill, and Right-Center Side-App Popover (Mobile/Desktop pane).
- **Entry Points:** `python -m src.main` (live app) and `python -m src.ui.overview_preview` (Chromium-free UI preview).

## 2. Filesystem & Safety Boundaries
- Only create, edit, or delete files inside `C:\Dev\Bowser\`.
- All sibling repositories under `C:\Dev\` are **strictly read-only** across file edits and shell commands (`PowerShell`, `python`, `git`).
- Store live runtime data (SQLite DB and Chromium profile folders) under `%APPDATA%\Bowser\`, overridable via `--data-dir`.
- Never overwrite or mutate live user databases under `%APPDATA%\Bowser\`. All automated tests and smoke runs MUST use `tmp_path` or `--data-dir <temp_dir>`.
- Do not embed secrets, tokens, or personal credentials in code, tests, or docs.

## 3. Architecture & PySide6 / QtWebEngine Invariants
- **Strict Layering:**
  - `src/ui/` — PySide6 widgets, neon glass QSS tokens (`src/ui/theme.py`), frameless hit-testing, overlays. NEVER import `sqlite3` or run raw SQL here.
  - `src/core/` — Pure-Python state machines (`EdgeHoverController`, `ShortcutRegistry`), protocols (`ViewportProtocol`), constants. NEVER import `sqlite3` or `QtWebEngine*` here.
  - `src/services/` — Workspace, tab, favorite, side-app, and profile lifecycle orchestration.
  - `src/repositories/` & `src/database/` — SQLite connection manager (`PRAGMA journal_mode=WAL;`, `PRAGMA foreign_keys=ON;`, `PRAGMA busy_timeout=5000;`), versioned idempotent migrations, and atomic transactions.
- **Qt 6 WebEngine Only:** Use `PySide6.QtWebEngineWidgets` and `PySide6.QtWebEngineCore`. NEVER use legacy Qt 5 / `QWebView` / `QtWebKit` imports.
- **Profile Lifetime Rule:** Every `QWebEngineProfile` MUST be owned by a long-lived `ProfileManager` and outlive every `QWebEnginePage` attached to it. Deleting a profile before its pages causes fatal Chromium crashes.
- **Mobile User-Agent Isolation:** Never mutate `setHttpUserAgent` on a main workspace profile. Mobile Side-Apps MUST use a dedicated mobile `QWebEngineProfile`.
- **Single Shortcut Authority:** Intercept hotkeys via one `QApplication`-level event filter (`ShortcutOverride` / `KeyPress`) backed by `src/core/shortcuts.py`. No scattered `QShortcut` definitions in widgets. Never bind `Ctrl+K`, `Ctrl+Space`, `Alt+Space`, `Alt+D`, `F8`, `F9`, `Ctrl+Shift+Space`, or `Ctrl+Alt+0–9`.
- **Overlay Z-Order & Reflow:** Mount the Top Glass Pill, Right Icon Popover, Spotlight URL bar, and corner toasts as direct children of `MainWindow` raised above the central `QStackedWidget` (never parented inside `QWebEngineView`). Hover overlays MUST NOT reflow the webpage.
- **UI & Multi-Monitor Hygiene:** Keep toolbar buttons compact emoji-only with clear tooltips (`setToolTip`) and clamp windows/overlays to the active screen's `availableGeometry()`.
- **Testability Rule:** Abstract browser viewports behind `ViewportProtocol` so `pytest` runs 100% cleanly under `QT_QPA_PLATFORM=offscreen` without spawning `QtWebEngineProcess.exe`.

## 4. Verification Gate
Run via PowerShell 7 (`pwsh`) as separate statements after every code change and report actual output before claiming completion:
```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\pytest.exe -q