#Requires -Version 5.1
<#
.SYNOPSIS
    Bootstraps C:\Dev\Bowser with a Python 3.11+ .venv, PySide6/QtWebEngine verification,
    pytest.ini, .gitignore, and GEMINI.md guardrails.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = 'C:\Dev\Bowser'
)

$ErrorActionPreference = 'Stop'

function Write-Utf8NoBom {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string]$Content
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Content, $utf8NoBom)
}

function Resolve-Python311Plus {
    $candidates = @(
        @{ Exe = 'py'; Args = @('-3.12') },
        @{ Exe = 'py'; Args = @('-3.13') },
        @{ Exe = 'py'; Args = @('-3.11') },
        @{ Exe = 'python'; Args = @() }
    )

    foreach ($c in $candidates) {
        if (-not (Get-Command $c.Exe -ErrorAction SilentlyContinue)) {
            continue
        }
        try {
            $verArgs = @($c.Args) + @('-c', 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
            $ver = & $c.Exe @verArgs 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver) {
                $parts = $ver.Trim().Split('.')
                if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11) {
                    $pathArgs = @($c.Args) + @('-c', 'import sys; print(sys.executable)')
                    $exePath = & $c.Exe @pathArgs 2>$null
                    if ($LASTEXITCODE -eq 0 -and $exePath) {
                        return $exePath.Trim()
                    }
                }
            }
        }
        catch {
            continue
        }
    }

    throw 'Python 3.11+ was not found via py launcher or PATH. Install Python 3.11+ and re-run.'
}

function Invoke-NativeChecked {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [Parameter(Mandatory)][string[]]$Arguments,
        [Parameter(Mandatory)][string]$StepName
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$StepName failed with exit code $LASTEXITCODE."
    }
}

$pushedLocation = $false
$fence = ([string][char]96) * 3

try {
    Write-Host "[1/6] Resolving Python 3.11+..." -ForegroundColor Cyan
    $pythonExe = Resolve-Python311Plus
    Write-Host "      Using: $pythonExe" -ForegroundColor DarkGray

    Write-Host "[2/6] Creating directory skeleton at $RepoRoot..." -ForegroundColor Cyan
    $dirs = @(
        $RepoRoot,
        (Join-Path $RepoRoot 'src'),
        (Join-Path $RepoRoot 'src\core'),
        (Join-Path $RepoRoot 'src\database'),
        (Join-Path $RepoRoot 'src\repositories'),
        (Join-Path $RepoRoot 'src\services'),
        (Join-Path $RepoRoot 'src\browser'),
        (Join-Path $RepoRoot 'src\ui'),
        (Join-Path $RepoRoot 'tests'),
        (Join-Path $RepoRoot 'scripts'),
        (Join-Path $RepoRoot 'docs')
    )
    foreach ($dir in $dirs) {
        New-Item -ItemType Directory -Path $dir -Force -ErrorAction Stop | Out-Null
    }

    $initFiles = @(
        'src\__init__.py',
        'src\core\__init__.py',
        'src\database\__init__.py',
        'src\repositories\__init__.py',
        'src\services\__init__.py',
        'src\browser\__init__.py',
        'src\ui\__init__.py',
        'tests\__init__.py'
    )
    foreach ($rel in $initFiles) {
        $fullPath = Join-Path $RepoRoot $rel
        if (-not (Test-Path $fullPath)) {
            Write-Utf8NoBom -Path $fullPath -Content ''
        }
    }

    Write-Host "[3/6] Creating .venv and installing dependencies..." -ForegroundColor Cyan
    $venvDir = Join-Path $RepoRoot '.venv'
    $venvPython = Join-Path $venvDir 'Scripts\python.exe'
    if (-not (Test-Path $venvPython)) {
        Invoke-NativeChecked -FilePath $pythonExe -Arguments @('-m', 'venv', $venvDir) -StepName 'Create .venv'
    }

    Invoke-NativeChecked -FilePath $venvPython -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip') -StepName 'Upgrade pip'

    $packages = @('PySide6', 'Pillow', 'httpx', 'pydantic', 'pytest')
    Invoke-NativeChecked -FilePath $venvPython -Arguments (@('-m', 'pip', 'install') + $packages) -StepName 'Install core packages'

    $frozen = & $venvPython -m pip freeze
    if ($LASTEXITCODE -ne 0) {
        throw "pip freeze failed with exit code $LASTEXITCODE."
    }
    Write-Utf8NoBom -Path (Join-Path $RepoRoot 'requirements.txt') -Content (($frozen -join "`n") + "`n")

    Write-Host "[4/6] Verifying QtWebEngineWidgets, Pillow, httpx, Pydantic, and SQLite FTS5..." -ForegroundColor Cyan
    $verifyCode = @'
import sqlite3
import httpx
import pydantic
import PIL
import PySide6
from PySide6 import QtWebEngineCore, QtWebEngineWidgets

con = sqlite3.connect(":memory:")
con.execute("CREATE VIRTUAL TABLE _fts_check USING fts5(body)")
con.close()

print(f"      PySide6:            {PySide6.__version__}")
print(f"      QtWebEngineCore:    {QtWebEngineCore.__name__} OK")
print(f"      QtWebEngineWidgets: {QtWebEngineWidgets.__name__} OK")
print(f"      Pillow:             {PIL.__version__}")
print(f"      httpx:              {httpx.__version__}")
print(f"      Pydantic:           {pydantic.__version__}")
print(f"      SQLite:             {sqlite3.sqlite_version} (FTS5 OK)")
'@
    Invoke-NativeChecked -FilePath $venvPython -Arguments @('-c', $verifyCode) -StepName 'Verify Python imports'

    Write-Host "[5/6] Writing GEMINI.md, pytest.ini, .gitignore, and README.md..." -ForegroundColor Cyan
    $geminiTemplate = @'
# GEMINI.md — Bowser Workspace Guardrails

## 1. Project Scope & Stack
- **App Name:** Bowser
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
- **Single Shortcut Authority:** Intercept hotkeys via one `QApplication`-level event filter (`ShortcutOverride` / `KeyPress`) backed by `src/core/shortcuts.py`. No scattered `QShortcut` definitions in widgets. Never bind `Ctrl+K`, `Ctrl+Space`, `Alt+Space`, `Alt+D`, `F8`, `F9`, `Ctrl+Shift+Space`, or `Ctrl+Alt+0-9`.
- **Overlay Z-Order & Reflow:** Mount the Top Glass Pill, Right Icon Popover, Spotlight URL bar, and corner toasts as direct children of `MainWindow` raised above the central `QStackedWidget` (never parented inside `QWebEngineView`). Hover overlays MUST NOT reflow the webpage.
- **UI & Multi-Monitor Hygiene:** Keep toolbar buttons compact emoji-only with clear tooltips (`setToolTip`) and clamp windows/overlays to the active screen's `availableGeometry()`.
- **Testability Rule:** Abstract browser viewports behind `ViewportProtocol` so `pytest` runs 100% cleanly under `QT_QPA_PLATFORM=offscreen` without spawning `QtWebEngineProcess.exe`.

## 4. Verification Gate
Run via PowerShell 7 (`pwsh`) as separate statements after every code change and report actual output before claiming completion:
__FENCE__powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\pytest.exe -q
__FENCE__
- All unit and UI tests must pass with zero failures and zero hangs.
- Keep keyboard shortcuts documented and synchronized in `README.md`.

## 5. Change Discipline
- Default to minimal, scoped diffs directly on `main` (no unsolicited refactors or branch sprawl).
- Do not add `build.ps1` / PyInstaller packaging until core runtime passes live smoke testing.
'@
    $geminiMd = $geminiTemplate.Replace('__FENCE__', $fence)
    Write-Utf8NoBom -Path (Join-Path $RepoRoot 'GEMINI.md') -Content ($geminiMd + "`n")

    $pytestIni = @'
[pytest]
testpaths = tests
addopts = -m "not live_ollama"
markers =
    live_ollama: Optional live smoke tests hitting http://127.0.0.1:11434
'@
    Write-Utf8NoBom -Path (Join-Path $RepoRoot 'pytest.ini') -Content ($pytestIni + "`n")

    $gitignore = @'
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
build/
dist/
*.db
*.db-wal
*.db-shm
.env
'@
    Write-Utf8NoBom -Path (Join-Path $RepoRoot '.gitignore') -Content ($gitignore + "`n")

    $readmePath = Join-Path $RepoRoot 'README.md'
    if (-not (Test-Path $readmePath)) {
        $readme = @'
# Bowser

Local-first, chromeless Windows 11 desktop browser built with Python, PySide6 (`QtWebEngine`), and SQLite (`WAL` + `FTS5`).

## Keyboard Shortcuts

*(Synchronized automatically with `src/core/shortcuts.py` during Pass 1-3.)*
'@
        Write-Utf8NoBom -Path $readmePath -Content ($readme + "`n")
    }

    Write-Host "[6/6] Initializing Git repository (main)..." -ForegroundColor Cyan
    if ((Get-Command 'git' -ErrorAction SilentlyContinue) -and -not (Test-Path (Join-Path $RepoRoot '.git'))) {
        Push-Location -Path $RepoRoot -ErrorAction Stop
        $pushedLocation = $true
        Invoke-NativeChecked -FilePath 'git' -Arguments @('init', '-b', 'main') -StepName 'git init'
    }
    else {
        Write-Host "      Skipped git init (.git already exists or git not in PATH)." -ForegroundColor DarkGray
    }

    Write-Host "`nBowser workspace is ready at $RepoRoot" -ForegroundColor Green
    Write-Host "Next: open $RepoRoot in Antigravity IDE (Planning Mode) and paste the Pass 1 prompt." -ForegroundColor Yellow
}
catch {
    Write-Error "Bootstrap failed: $_"
    exit 1
}
finally {
    if ($pushedLocation) {
        Pop-Location
    }
}