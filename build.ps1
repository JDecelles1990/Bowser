#Requires -Version 5.1
<#
.SYNOPSIS
    Builds Bowser into dist\Bowser\Bowser.exe (--onedir) using the repo-local .venv.
#>
[CmdletBinding()]
param(
    [switch]$InstallPyInstaller,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$PyInstallerExe = Join-Path $RepoRoot '.venv\Scripts\pyinstaller.exe'
$SpecFile = Join-Path $RepoRoot 'bowser.spec'
$DistDir = Join-Path $RepoRoot 'dist\Bowser'

if (-not (Test-Path $VenvPython)) {
    throw "Virtual environment python not found at $VenvPython. Run bootstrap-bowser.ps1 first."
}

if ($InstallPyInstaller) {
    Write-Host "[1/3] Installing build dependencies (.[build]) into .venv..." -ForegroundColor Cyan
    $uvCmd = Get-Command 'uv' -ErrorAction SilentlyContinue
    if ($uvCmd) {
        & $uvCmd.Source pip install --python $VenvPython -e "$RepoRoot[build]"
    }
    else {
        & $VenvPython -m pip install -e "$RepoRoot[build]"
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install .[build] dependencies (exit code $LASTEXITCODE)."
    }
}

if (-not (Test-Path $PyInstallerExe)) {
    throw "PyInstaller not found at $PyInstallerExe. Re-run with -InstallPyInstaller."
}

Write-Host "[2/3] Running PyInstaller (--onedir) on bowser.spec..." -ForegroundColor Cyan
$pyiArgs = @('--noconfirm')
if ($Clean) {
    $pyiArgs += '--clean'
}
$pyiArgs += $SpecFile

Push-Location $RepoRoot
try {
    & $PyInstallerExe @pyiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}

Write-Host "[3/3] Verifying required QtWebEngine runtime artifacts in $DistDir..." -ForegroundColor Cyan
$requiredFiles = @(
    'Bowser.exe',
    'QtWebEngineProcess.exe',
    'icudtl.dat',
    'qtwebengine_resources.pak'
)

$missing = @()
foreach ($fileName in $requiredFiles) {
    $found = Get-ChildItem -Path $DistDir -Filter $fileName -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $found) {
        $missing += $fileName
    }
    else {
        Write-Host "      OK: $($found.FullName)" -ForegroundColor DarkGray
    }
}

if ($missing.Count -gt 0) {
    throw "Build incomplete! Missing required runtime files in $DistDir`: $($missing -join ', ')"
}

Write-Host "`nBowser build succeeded: $(Join-Path $DistDir 'Bowser.exe')" -ForegroundColor Green
