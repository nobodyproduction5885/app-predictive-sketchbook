[CmdletBinding()]
param([string]$PhotoshootRepo = '')

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Repo = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $Repo

& (Join-Path $PSScriptRoot 'Test.ps1')
if ($LASTEXITCODE -ne 0) { throw "Sketchbook source validation failed with exit code $LASTEXITCODE." }

$Arguments = @('-NoProfile','-ExecutionPolicy','Bypass','-File',(Join-Path $PSScriptRoot 'Test-Photoshoot.ps1'))
if ($PhotoshootRepo) { $Arguments += @('-PhotoshootRepo', $PhotoshootRepo) }
& pwsh @Arguments
if ($LASTEXITCODE -ne 0) { throw "Repo Photoshoot visual acceptance failed with exit code $LASTEXITCODE." }

Write-Host 'Automated Sketchbook source + visual acceptance PASS.'
