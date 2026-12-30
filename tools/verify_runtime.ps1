# Compare a staged or extracted desktop runtime with the exact frozen build.
param([Parameter(Mandatory)][string]$AppDirectory)
$ErrorActionPreference = 'Stop'
$runtime = (Resolve-Path -LiteralPath "$PSScriptRoot\..\dist\sentry-engine\sentry-runtime").Path
$packaged = Join-Path $AppDirectory 'sentry-runtime'
$libraries = @(Get-ChildItem -LiteralPath $runtime -File -Recurse -Force)
if (!$libraries.Count -or $libraries.Count -ne @(Get-ChildItem -LiteralPath $packaged -File -Recurse -Force).Count) {
    throw 'Unexpected runtime file count. Use a fresh release folder.'
}
foreach ($library in $libraries) {
    $relative = [IO.Path]::GetRelativePath($runtime, $library.FullName)
    if ((Get-FileHash -LiteralPath "$packaged\$relative").Hash -ne (Get-FileHash -LiteralPath $library.FullName).Hash) {
        throw "Packaged runtime mismatch for $relative"
    }
}
Write-Output "PASS Verified $($libraries.Count) runtime files"
