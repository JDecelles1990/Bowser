#Requires -Version 5.1
<#
.SYNOPSIS
    Runs compiled Bowser.exe --smoke-test against a clean disposable temp directory.
#>
[CmdletBinding()]
param(
    [string]$ExePath = 'dist\Bowser\Bowser.exe'
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ResolvedExe = if ([System.IO.Path]::IsPathRooted($ExePath)) {
    $ExePath
}
else {
    Join-Path $RepoRoot $ExePath
}

if (-not (Test-Path $ResolvedExe)) {
    throw "Compiled executable not found at $ResolvedExe. Run .\build.ps1 first."
}

$SmokeDir = Join-Path $env:TEMP 'Bowser_SmokeTest'
if (Test-Path $SmokeDir) {
    Remove-Item -Path $SmokeDir -Recurse -Force
}
New-Item -ItemType Directory -Path $SmokeDir -Force | Out-Null

Write-Host "Running compiled smoke test against disposable directory: $SmokeDir" -ForegroundColor Cyan
$proc = Start-Process -FilePath $ResolvedExe `
    -ArgumentList @('--data-dir', $SmokeDir, '--smoke-test') `
    -Wait `
    -PassThru

if ($proc.ExitCode -ne 0) {
    throw "Smoke test failed: Bowser.exe exited with code $($proc.ExitCode)."
}

$DbFile = Join-Path $SmokeDir 'bowser.db'
if (-not (Test-Path $DbFile)) {
    throw "Smoke test failed: expected SQLite WAL database was not created at $DbFile."
}

$DbSize = (Get-Item $DbFile).Length
if ($DbSize -le 0) {
    throw "Smoke test failed: SQLite database at $DbFile is empty."
}

Write-Host "Smoke test PASSED (exit code 0, WAL DB created: $DbFile, $DbSize bytes)" -ForegroundColor Green
