# Run with PowerShell 7.4+ from the trusted Sentry checkout after installing
# the project dependencies and building and validating the Python sidecar.
#Requires -Version 7.4
param([switch]$Installer, [switch]$Development)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    $triple = (rustc -vV | Select-String '^host: ').Line.Substring(6)
    if ($triple -notin @('x86_64-pc-windows-msvc','x86_64-pc-windows-gnu')) {
        throw 'Use a native Windows x64 Rust toolchain.'
    }
    $native = 'desktop\src-tauri'
    & .\.venv\Scripts\python.exe -I -B tools\verify_release.py --metadata-only
    $engine = 'dist\sentry-engine\sentry-engine.exe'
    $runtime = (Resolve-Path -LiteralPath 'dist\sentry-engine\sentry-runtime').Path
    $bin = New-Item -ItemType Directory -Force "$native\binaries"
    Copy-Item -LiteralPath $engine -Destination "$bin\sentry-engine-$triple.exe" -Force
    npm --prefix desktop test
    npm --prefix desktop run build
    cargo fetch --locked --manifest-path "$native\Cargo.toml" --target $triple
    $noticeArgs = @('--target', $triple)
    if ($Development) { $noticeArgs += '--development' }
    & .\.venv\Scripts\python.exe -I -B tools\release_notices.py @noticeArgs
    cargo test --locked --manifest-path "$native\Cargo.toml"
    cargo build --locked --release --manifest-path "$native\Cargo.toml"
    $meta = cargo metadata --locked --manifest-path "$native\Cargo.toml" --no-deps --format-version 1 | ConvertFrom-Json
    $release = Join-Path $meta.target_directory 'release'
    $out = (New-Item -ItemType Directory -Force 'dist\Sentry-release').FullName
    Copy-Item -LiteralPath "$release\sentry-desktop.exe" -Destination "$out\Sentry.exe" -Force
    Copy-Item -LiteralPath "$release\sentry-engine.exe" -Destination $out -Force
    if ((Get-FileHash $engine).Hash -ne (Get-FileHash "$out\sentry-engine.exe").Hash) {
        throw 'The bundled engine differs from the validated sidecar.'
    }
    # Keep the runtime as a directory, including the nested grammar modules.
    Copy-Item -LiteralPath $runtime -Destination $out -Recurse -Force
    & "$PSScriptRoot\verify_runtime.ps1" -AppDirectory $out
    $files = @("$out\Sentry.exe","$out\sentry-engine.exe","$out\sentry-runtime")
    if ($triple -eq 'x86_64-pc-windows-gnu') {
        Copy-Item -LiteralPath "$release\WebView2Loader.dll" -Destination $out -Force
        $files += "$out\WebView2Loader.dll"
    }
    Copy-Item -LiteralPath 'desktop\node_modules\@fontsource-variable\inter\LICENSE' -Destination "$out\Inter-LICENSE.txt" -Force
    $files += "$out\Inter-LICENSE.txt"
    Copy-Item -LiteralPath 'LICENSE' -Destination "$out\LICENSE.txt" -Force
    $files += "$out\LICENSE.txt"
    foreach ($name in @('THIRD-PARTY-NOTICES.txt', 'THIRD-PARTY-SOURCES.zip')) {
        Copy-Item -LiteralPath "build\release\$name" -Destination $out -Force
        $files += "$out\$name"
    }
    Compress-Archive -LiteralPath $files -DestinationPath 'dist\Sentry-windows-x64.zip' -Force
    Get-FileHash 'dist\Sentry-windows-x64.zip'
    if ($Installer) {
        # Tauri patches bundle metadata into the main binary. Keep the tested
        # Cargo output untouched and use the configured name for the setup EXE.
        $config = Get-Content -LiteralPath "$native\tauri.conf.json" -Raw | ConvertFrom-Json
        Copy-Item -LiteralPath "$out\Sentry.exe" -Destination "$release\$($config.mainBinaryName).exe" -Force
        Push-Location -LiteralPath 'desktop'
        try {
            & .\node_modules\.bin\tauri.cmd bundle --ci --bundles nsis --no-sign
        } finally {
            Pop-Location
        }
        $setup = "$release\bundle\nsis\$($config.productName)_$($config.version)_x64-setup.exe"
        Copy-Item -LiteralPath $setup -Destination 'dist\Sentry-Setup-x64.exe' -Force
        Get-FileHash 'dist\Sentry-Setup-x64.exe'
    }
    $artifacts = @('Sentry-windows-x64.zip')
    if ($Installer) { $artifacts += 'Sentry-Setup-x64.exe' }
    $artifacts | Sort-Object | ForEach-Object {
        $hash = (Get-FileHash -LiteralPath "dist\$_").Hash.ToLowerInvariant()
        "$hash  $_"
    } | Set-Content -LiteralPath 'dist\SHA256SUMS.txt' -Encoding ascii
} finally {
    Pop-Location
}
