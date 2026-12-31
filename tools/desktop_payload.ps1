#Requires -Version 7.4
# Local build tests only. Check for stale packages before extraction, then
# independently compare executable files with the build before any launch.
function Assert-TestPackage([string]$Path) {
    $name = Split-Path -Leaf $Path
    $manifest = Join-Path (Split-Path -Parent $Path) 'SHA256SUMS.txt'
    $rows = @(Get-Content -LiteralPath $manifest | Where-Object { $_.EndsWith("  $name") })
    if ($rows.Count -ne 1 -or $rows[0] -ne "$((Get-FileHash -LiteralPath $Path).Hash)  $name") {
        throw "Missing, ambiguous or stale package checksum for $name"
    }
}

function Get-InstallerAppHash([string]$Path) {
    # Tauri stamps the NSIS bundle type during packaging and restores the
    # original executable afterwards. Reproduce only that exact change in
    # memory so the hash still verifies every byte of the extracted file.
    $bytes = [IO.File]::ReadAllBytes($Path)
    $marker = '__TAURI_BUNDLE_TYPE_VAR_UNK'
    $view = [Text.Encoding]::Latin1.GetString($bytes)
    $offset = $view.IndexOf($marker, [StringComparison]::Ordinal)
    if ($offset -lt 0 -or $offset -ne $view.LastIndexOf($marker, [StringComparison]::Ordinal)) {
        throw 'Expected one Tauri bundle marker in the unbundled application'
    }
    [Text.Encoding]::ASCII.GetBytes('NSS').CopyTo($bytes, ($offset + $marker.Length - 3))
    return [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
}

function Assert-DesktopPayload(
    [string]$AppDirectory, [string]$ReleaseDirectory,
    [ValidateSet('Portable','Installer','Installed')][string]$Layout
) {
    $desktop = Join-Path $ReleaseDirectory 'sentry-desktop.exe'
    $expected = @{
        'Sentry.exe' = if ($Layout -eq 'Portable') {
            (Get-FileHash -LiteralPath $desktop).Hash
        } else {
            Get-InstallerAppHash $desktop
        }
    }
    $files = @('sentry-engine.exe', 'Inter-LICENSE.txt')
    if (Test-Path -LiteralPath "$ReleaseDirectory\WebView2Loader.dll") { $files += 'WebView2Loader.dll' }
    foreach ($file in $files) {
        $expected[$file] = (Get-FileHash -LiteralPath "$ReleaseDirectory\$file").Hash
    }
    # The caller checks the runtime tree and release materials separately.
    $allowed = @($expected.Keys) + @('LICENSE.txt','THIRD-PARTY-NOTICES.txt','THIRD-PARTY-SOURCES.zip','sentry-runtime')
    if ($Layout -eq 'Installed') { $allowed += 'uninstall.exe' }
    foreach ($item in Get-ChildItem -LiteralPath $AppDirectory -Force) {
        if ($item.Name -cnotin $allowed -or $item.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint) -or
            $item.PSIsContainer -ne ($item.Name -ceq 'sentry-runtime')) {
            throw "Unexpected desktop package entry for $($item.Name)"
        }
    }
    foreach ($file in $expected.Keys) {
        if ((Get-FileHash -LiteralPath "$AppDirectory\$file").Hash -ne $expected[$file]) {
            throw "Unexpected desktop content for $file"
        }
    }
}
