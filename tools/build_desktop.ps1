# Run with PowerShell 7.4+ from the trusted Sentry checkout after installing
# the project dependencies and building and validating the Python sidecar.
#Requires -Version 7.4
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
    $engine = 'dist\sentry-engine-x86_64-pc-windows-msvc.exe'
    $bin = New-Item -ItemType Directory -Force "$native\binaries"
    Copy-Item -LiteralPath $engine -Destination "$bin\sentry-engine-$triple.exe" -Force
    npm --prefix desktop test
    npm --prefix desktop run build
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
    $files = @("$out\Sentry.exe","$out\sentry-engine.exe")
    if ($triple -eq 'x86_64-pc-windows-gnu') {
        Copy-Item -LiteralPath "$release\WebView2Loader.dll" -Destination $out -Force
        $files += "$out\WebView2Loader.dll"
    }
    Copy-Item -LiteralPath 'desktop\node_modules\@fontsource-variable\inter\LICENSE' -Destination "$out\Inter-LICENSE.txt" -Force
    $files += "$out\Inter-LICENSE.txt"
    Compress-Archive -LiteralPath $files -DestinationPath 'dist\Sentry-windows-x64.zip' -Force
    Get-FileHash 'dist\Sentry-windows-x64.zip'
} finally {
    Pop-Location
}
