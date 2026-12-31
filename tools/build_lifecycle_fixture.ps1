#Requires -Version 7.4
# Build test-only installers from the trusted local Tauri build. Never distribute them.
param(
    [Parameter(Mandatory)][guid]$RunId,
    [string]$SevenZip = '7z.exe',
    [switch]$Phase3
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..").Path
$id = $RunId.ToString('N')
$work = "$root\build\lifecycle-$id"
$target = "$root\desktop\src-tauri\target"
$template = "$target\release\nsis\x64"
$compiler = "$target\.tauri\NSIS-3.13\makensis.exe"
$plugins = "$target\.tauri\NSIS-plugins\nsis_tauri_utils-0.6.1\Plugins\x86-unicode"
if ($root -match '[$"]' -or (Get-Item -LiteralPath $work).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
    throw 'Expected a plain test path suitable for the generated NSIS script'
}

function Expand-Setup([string]$Setup, [string]$Hash, [string]$Destination) {
    if (!$Hash -or (Get-FileHash -LiteralPath $Setup).Hash -ne $Hash) {
        throw "Setup checksum mismatch for $Setup"
    }
    New-Item -ItemType Directory -Path $Destination | Out-Null
    & $SevenZip x $Setup "-o$Destination" Sentry.exe sentry-engine.exe WebView2Loader.dll LICENSE.txt Inter-LICENSE.txt 'THIRD-PARTY-*' 'sentry-runtime\*' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Failed to extract the installer payload' }
}

function New-TestSetup([string]$Name, [string]$Version, [string]$Payload, [bool]$Legacy) {
    $stage = "$work\$Name"
    Copy-Item -LiteralPath $template -Destination $stage -Recurse
    $scriptPath = "$stage\installer.nsi"
    $source = [IO.File]::ReadAllText($scriptPath)
    if (!$source.Contains('!define INSTALLMODE "currentUser"') -or !$source.Contains('!define OUTFILE "nsis-output.exe"')) {
        throw 'Review changed Tauri installer settings before running lifecycle tests'
    }
    $defines = @{
        PRODUCTNAME = "SentryTest-$id"
        MANUFACTURER = "SentryTest-$id"
        BUNDLEID = "dev.sentry.inspector.test.$id"
        VERSION = $Version
        VERSIONWITHBUILD = "$Version.0"
        MAINBINARYSRCPATH = "$Payload\Sentry.exe"
        INSTALLWEBVIEW2MODE = ''
    }
    foreach ($key in $defines.Keys) {
        $pattern = '(?m)^!define ' + $key + ' "[^"\r\n]*"'
        if ([regex]::Matches($source, $pattern).Count -ne 1) { throw "Unexpected NSIS definition for $key" }
        $source = $source -creplace $pattern, ('!define {0} "{1}"' -f $key, $defines[$key])
    }

    # The archived single-file sidecar predates the runtime directory and notice bundle.
    if ($Legacy) { $source = $source -replace '(?m)^.*(?:sentry-runtime|THIRD-PARTY-|[=\\]LICENSE\.txt).*$', '' }
    $source = $source -creplace '(?m)^( +File /a "/oname=([^"]+)" )"[^"]+"', {
        $file = [IO.Path]::GetFullPath("$Payload\$($_.Groups[2].Value)")
        if (!$file.StartsWith("$Payload\", [StringComparison]::OrdinalIgnoreCase) -or ![IO.File]::Exists($file)) {
            throw 'Installer file list does not match the extracted payload'
        }
        $_.Groups[1].Value + '"' + $file + '"'
    }
    [IO.File]::WriteAllText($scriptPath, $source, [Text.Encoding]::UTF8)
    foreach ($file in Get-ChildItem -LiteralPath $stage -Recurse -File -Include *.nsi,*.nsh) {
        $content = [IO.File]::ReadAllText($file.FullName)
        $content = $content.Replace('$SMPROGRAMS', "$work\Programs").Replace('$DESKTOP', "$work\Desktop")
        $content = $content.Replace('$APPDATA', "$work\Roaming").Replace('$LOCALAPPDATA', "$work\Local")
        if ($content -match '\$(SMPROGRAMS|DESKTOP|APPDATA|LOCALAPPDATA)\b') { throw 'Unmapped shell directory' }
        [IO.File]::WriteAllText($file.FullName, $content, [Text.Encoding]::UTF8)
    }
    & $compiler /V2 "/DADDITIONALPLUGINSPATH=$plugins" $scriptPath
    if ($LASTEXITCODE -ne 0) { throw "Failed to build $Name" }
    $info = (Get-Item -LiteralPath "$stage\nsis-output.exe").VersionInfo
    if ($info.ProductName -ne $defines.PRODUCTNAME -or $info.ProductVersion -ne $Version) {
        throw "Unexpected test installer identity for $Name"
    }
}

$manifest = Get-Content -LiteralPath "$root\dist\SHA256SUMS.txt" -Raw
if ($manifest -notmatch '(?m)^([a-f0-9]{64})  Sentry-Setup-x64\.exe\r?$') { throw 'Missing setup checksum' }
Expand-Setup "$root\dist\Sentry-Setup-x64.exe" $Matches[1] "$work\current"
& "$PSScriptRoot\verify_runtime.ps1" -AppDirectory "$work\current"
$previous = "$work\current"
if ($Phase3) {
    $previous = "$work\legacy"
    Expand-Setup "$root\dist\phase-3\Sentry-Setup-x64.exe" 'DA9D49FBC783684CEDD67EFF223B4E30F324CBE74A53234427DF5B471CBE8BEA' $previous
}
$version = (Get-Item -LiteralPath "$root\dist\Sentry-Setup-x64.exe").VersionInfo.ProductVersion
if ([version]$version -le [version]'0.1.0') { throw 'Expected an upgrade from the Phase 3 baseline' }
New-TestSetup 'before' '0.1.0' $previous $Phase3.IsPresent
New-TestSetup 'after' $version "$work\current" $false
