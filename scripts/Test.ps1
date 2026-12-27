[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Root = Split-Path $PSScriptRoot -Parent
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { throw 'Run scripts\Setup.ps1 -Development first.' }
Push-Location $Root
try {
    & node scripts/check-source.mjs
    if ($LASTEXITCODE -ne 0) { throw 'Source checks failed.' }
    # Compile into an owned temporary directory and compare with the shipped UI.
    # A validation command must not silently repair tracked build output.
    & node scripts/build-ui.mjs --check
    if ($LASTEXITCODE -ne 0) { throw 'TypeScript compilation or precompiled UI parity failed.' }
    & $Python -m coverage run -m pytest
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
    & $Python -m coverage report
    if ($LASTEXITCODE -ne 0) { throw 'Coverage report failed.' }
} finally { Pop-Location }
