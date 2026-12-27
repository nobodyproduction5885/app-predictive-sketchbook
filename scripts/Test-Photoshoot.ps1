[CmdletBinding()]
param(
    [string]$PhotoshootRepo = '',
    [switch]$AllowMissingBaseline
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Repo = Split-Path $PSScriptRoot -Parent
if (-not $PhotoshootRepo) {
    $PhotoshootRepo = Join-Path (Split-Path $Repo -Parent) 'dev-repo-photoshoot'
}
$PhotoshootRepo = [IO.Path]::GetFullPath($PhotoshootRepo)
$Cli = Join-Path $PhotoshootRepo 'dist-node\cli.js'

if (-not (Test-Path -LiteralPath $Cli)) {
    throw "Repo Photoshoot CLI is missing at '$Cli'. Build Nobodyworld/dev-repo-photoshoot first."
}
if (-not (Test-Path -LiteralPath (Join-Path $Repo '.venv\Scripts\python.exe'))) {
    throw "Sketchbook development environment is missing. Run scripts\Setup.ps1 -Development first."
}
$NodeCommand = Get-Command node -ErrorAction SilentlyContinue
if (-not $NodeCommand) { throw 'Node.js is required to run the Repo Photoshoot source CLI.' }
$Node = $NodeCommand.Source

$BaselineFiles = @(
    'evidence\photoshoot\welcome-wide.png',
    'evidence\photoshoot\sample-workbench-wide.png',
    'evidence\photoshoot\sample-review-wide.png',
    'evidence\photoshoot\sample-publish-wide.png',
    'evidence\photoshoot\sample-compact.png',
    '.photoshoot\approved\welcome-wide.json',
    '.photoshoot\approved\sample-workbench-wide.json',
    '.photoshoot\approved\sample-review-wide.json',
    '.photoshoot\approved\sample-publish-wide.json',
    '.photoshoot\approved\sample-compact.json'
)
if (-not $AllowMissingBaseline) {
    $Missing = @($BaselineFiles | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Repo $_)) })
    if ($Missing.Count) {
        throw "Approved Photoshoot baseline set is incomplete: $($Missing -join ', '). Run once with -AllowMissingBaseline, review candidates in Repo Photoshoot, and explicitly approve them before using this as a regression gate."
    }
}

$OriginalHome = $env:PHOTOSHOOT_HOME
$OriginalDisableDemo = $env:PHOTOSHOOT_DISABLE_DEMO
$RunExit = 0
try {
    $env:PHOTOSHOOT_HOME = Join-Path $Repo '.nw\photoshoot'
    $env:PHOTOSHOOT_DISABLE_DEMO = '1'
    New-Item -ItemType Directory -Path $env:PHOTOSHOOT_HOME -Force | Out-Null

    Write-Host "Repo Photoshoot: $PhotoshootRepo"
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $PhotoshootHead = (& git -C $PhotoshootRepo rev-parse HEAD 2>$null)
        if ($LASTEXITCODE -eq 0 -and $PhotoshootHead) { Write-Host "Repo Photoshoot HEAD: $($PhotoshootHead.Trim())" }
    }

    & $Node $Cli register $Repo
    if ($LASTEXITCODE -ne 0) { throw "Repo Photoshoot registration failed with exit code $LASTEXITCODE." }

    & $Node $Cli doctor
    if ($LASTEXITCODE -ne 0) { throw "Repo Photoshoot doctor failed with exit code $LASTEXITCODE." }

    if ($AllowMissingBaseline) {
        Write-Warning 'Candidate capture mode: approved baselines are not required. This does not establish zero-difference visual acceptance.'
    }

    & $Node $Cli run --project predictive-sketchbook --pack test-evidence
    $RunExit = $LASTEXITCODE
}
finally {
    $env:PHOTOSHOOT_HOME = $OriginalHome
    $env:PHOTOSHOOT_DISABLE_DEMO = $OriginalDisableDemo
}

switch ($RunExit) {
    0 { Write-Host 'Repo Photoshoot test-evidence pack PASS.' }
    1 { Write-Host 'Repo Photoshoot CHANGED: at least one approved visual baseline differs.' }
    2 { Write-Host 'Repo Photoshoot FAILED: capture or validation failed.' }
    default { Write-Host "Repo Photoshoot returned unexpected exit code $RunExit." }
}
exit $RunExit
