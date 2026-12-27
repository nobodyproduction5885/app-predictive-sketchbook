[CmdletBinding()]
param([int]$Port = 3178, [string]$DataDirectory = '')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { & (Join-Path $PSScriptRoot 'scripts\Setup.ps1') }
if (-not (Test-Path -LiteralPath $Python)) { throw 'Setup did not create the application environment.' }
Push-Location $PSScriptRoot
try {
    $Arguments = @('-m', 'sketchbook', '--port', "$Port", '--open')
    if ($DataDirectory) { $Arguments += @('--data-dir', $DataDirectory) }
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Sketchbook exited with code $LASTEXITCODE." }
} finally { Pop-Location }
