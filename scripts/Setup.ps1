[CmdletBinding()]
param([switch]$Development)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Root = Split-Path $PSScriptRoot -Parent
$Python = Join-Path $Root '.venv\Scripts\python.exe'
Push-Location $Root
try {
    if (-not (Test-Path -LiteralPath $Python)) {
        $BasePython = Get-Command python -ErrorAction SilentlyContinue
        if ($null -eq $BasePython) { throw 'Install Python 3.13 x64 and enable its PATH option, then run this script again.' }
        & $BasePython.Source -c 'import sys; assert (3,11) <= sys.version_info < (3,15), "Python 3.11 through 3.14 is required"'
        if ($LASTEXITCODE -ne 0) { throw 'The available Python version is unsupported.' }
        & $BasePython.Source -m venv (Join-Path $Root '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the application virtual environment.' }
    }
    & $Python -m pip install -r (Join-Path $Root 'requirements.lock')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. No user project was modified.' }
    if ($Development) {
        & $Python -m pip install -r (Join-Path $Root 'requirements-dev.lock')
        if ($LASTEXITCODE -ne 0) { throw 'Development dependency installation failed.' }
        & npm ci
        if ($LASTEXITCODE -ne 0) { throw 'Node development dependency installation failed.' }
    }
    Write-Host 'Setup finished. Run .\Start-Sketchbook.ps1 to open the workbench.'
    if ($null -eq (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        Write-Warning 'FFmpeg/FFprobe were not found. Anchor generation and projects work; configure these tools in Settings before motion import/generation or video export.'
    }
} finally { Pop-Location }
