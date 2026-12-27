[CmdletBinding()]
param([switch]$BootstrapBuildTools)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Root = Split-Path $PSScriptRoot -Parent
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$ToolRoot = Join-Path $Root '.build-tools\tauri-cli'
$CargoTauri = Join-Path $ToolRoot 'bin\cargo-tauri.exe'
if ($env:OS -ne 'Windows_NT') { throw 'Build the Windows installer on Windows.' }
if (-not (Test-Path -LiteralPath $Python)) { throw 'Run scripts\Setup.ps1 -Development first.' }
if ($null -eq (Get-Command cargo -ErrorAction SilentlyContinue)) { throw 'Install the Rust MSVC toolchain and Visual Studio C++ Build Tools first.' }
if (-not (Test-Path -LiteralPath (Join-Path $Root 'src-tauri\Cargo.lock'))) {
    throw 'Cargo.lock is missing. Generate and review it explicitly in src-tauri, commit it on the validation branch, and rerun. Builds never resolve an unlocked dependency graph.'
}
& (Join-Path $PSScriptRoot 'Test.ps1')
Push-Location $Root
try {
    if ($BootstrapBuildTools) {
        # Installs are explicit and scoped to this checkout, not global tool directories.
        & $Python -m pip install 'pyinstaller==6.19.0'
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller installation failed.' }
        & cargo install tauri-cli --version 2.10.1 --locked --root $ToolRoot
        if ($LASTEXITCODE -ne 0) { throw 'Checkout-local Tauri CLI installation failed.' }
    }
    if (-not (Test-Path -LiteralPath $CargoTauri)) {
        throw 'The checkout-local Tauri CLI is missing. Rerun with -BootstrapBuildTools to authorize installation into .build-tools.'
    }
    & $Python -c 'import importlib.metadata as m; assert m.version("pyinstaller") == "6.19.0", "PyInstaller 6.19.0 is required"'
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 6.19.0 is required in this checkout environment.' }
    $BundlerTools = Join-Path $Root 'src-tauri\target\.tauri\NSIS\makensis.exe'
    if (-not $BootstrapBuildTools -and -not (Test-Path -LiteralPath $BundlerTools)) {
        throw 'Checkout-local NSIS is missing. Rerun with -BootstrapBuildTools to allow the pinned Tauri bundler to restore it.'
    }
    $OriginalPath = $env:PATH
    $OriginalEncodedRustFlags = $env:CARGO_ENCODED_RUSTFLAGS
    try {
        $env:PATH = (Join-Path $ToolRoot 'bin') + [IO.Path]::PathSeparator + $OriginalPath
        # Rust embeds source locations in panic messages even without debug symbols.
        # Encoded flags preserve paths containing spaces and the caller's existing flags.
        [string[]]$RustFlags = if ($null -ne $OriginalEncodedRustFlags) {
            @($OriginalEncodedRustFlags -split [char]31 | Where-Object { $_ })
        } elseif ($env:RUSTFLAGS) {
            @($env:RUSTFLAGS -split '\s+' | Where-Object { $_ })
        } else { @() }
        $BuildUserProfile = [Environment]::GetFolderPath('UserProfile')
        $BuildCargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $BuildUserProfile '.cargo' }
        $RustFlags += @(
            "--remap-path-prefix=$BuildUserProfile=/user",
            "--remap-path-prefix=$BuildCargoHome=/cargo",
            "--remap-path-prefix=$Root=/sketchbook"
        )
        $env:CARGO_ENCODED_RUSTFLAGS = $RustFlags -join [char]31
        $CliVersion = & cargo tauri --version
        if ($LASTEXITCODE -ne 0 -or ($CliVersion -join '').Trim() -ne 'tauri-cli 2.10.1') {
            throw 'The checkout-local Tauri CLI version is not 2.10.1.'
        }
        Push-Location src-tauri
        try {
            & cargo fmt --check
            if ($LASTEXITCODE -ne 0) { throw 'Rust formatting check failed. Run cargo fmt explicitly, review and commit the changes, then rerun.' }
        } finally { Pop-Location }
        & $Python (Join-Path $PSScriptRoot 'prepare-integration-identity.py')
        if ($LASTEXITCODE -ne 0) { throw 'Integration identity preparation failed.' }
        $IdentityRoot = Join-Path $Root 'build\integration-identity'
        # AnyIO's test runner optionally imports _pytest; HTTPX's optional CLI imports
        # Pygments. Neither entry point is used by the production application.
        & $Python -m PyInstaller --noconfirm --clean --onedir --name predictive-sketchbook-host --paths $Root --paths $IdentityRoot --collect-submodules sketchbook --exclude-module pytest --exclude-module _pytest --exclude-module httpx._main --add-data "$Root\web;web" --add-data "$IdentityRoot\integration-identity.json;sketchbook" --distpath build/host --workpath build/pyinstaller --specpath build scripts/host_entry.py
        if ($LASTEXITCODE -ne 0) { throw 'The native media host build failed.' }
        & $Python (Join-Path $PSScriptRoot 'check-native-host.py') (Join-Path $Root 'build\host\predictive-sketchbook-host\predictive-sketchbook-host.exe')
        if ($LASTEXITCODE -ne 0) { throw 'Development-only modules entered the native media host. Do not distribute this build.' }
        & $Python (Join-Path $PSScriptRoot 'check-packaged-integration.py') (Join-Path $Root 'build\host\predictive-sketchbook-host\predictive-sketchbook-host.exe')
        if ($LASTEXITCODE -ne 0) { throw 'Packaged integration manifest acceptance failed. Do not distribute this build.' }
        @{ bundle = @{ useLocalToolsDir = $true; resources = @{ '../build/host/predictive-sketchbook-host/' = 'host/' } } } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath 'src-tauri/tauri.bundle.json' -Encoding UTF8
        Push-Location src-tauri
        try {
            $NoticeInputs = Join-Path $Root 'build\native-notices'
            New-Item -ItemType Directory -Path $NoticeInputs -Force | Out-Null
            # Capture the actual compiled crates, including fresh cached artifacts.
            # Notices are generated after compilation and before installer bundling.
            & cargo tauri build --config tauri.bundle.json --no-bundle -- --locked --message-format=json-render-diagnostics | Tee-Object -FilePath (Join-Path $NoticeInputs 'cargo-artifacts.jsonl')
            if ($LASTEXITCODE -ne 0) { throw 'Native compilation failed.' }
            & $Python (Join-Path $PSScriptRoot 'native_notices.py')
            if ($LASTEXITCODE -ne 0) { throw 'Native third-party notice generation failed. Do not distribute this build.' }
            & $Python (Join-Path $PSScriptRoot 'native_notices.py') --check
            if ($LASTEXITCODE -ne 0) { throw 'Native third-party notice coverage check failed.' }
            & cargo tauri bundle --config tauri.bundle.json --bundles nsis --no-sign
            if ($LASTEXITCODE -ne 0) { throw 'Native installer bundling failed.' }
            # A successful compiler exit is not sufficient if it leaks local build paths.
            & $Python -c 'from pathlib import Path; import sys; data=Path(sys.argv[1]).read_bytes(); paths=[p for p in sys.argv[2:] if p]; assert all(p.encode("utf-8") not in data and p.encode("utf-16-le") not in data for p in paths), "Native executable contains a build-machine path"' (Join-Path $Root 'src-tauri\target\release\predictive-sketchbook-desktop.exe') $Root $BuildUserProfile $BuildCargoHome
            if ($LASTEXITCODE -ne 0) { throw 'Native build-path provenance check failed. Do not distribute this installer.' }
            Write-Host 'Installer output: src-tauri\target\release\bundle\nsis'
            Write-Host 'Install and run the native acceptance journey before calling this build validated.'
        } finally { Pop-Location }
    } finally {
        $env:PATH = $OriginalPath
        $env:CARGO_ENCODED_RUSTFLAGS = $OriginalEncodedRustFlags
    }
} finally { Pop-Location }
