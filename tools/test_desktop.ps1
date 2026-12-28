#Requires -Version 7.4
# Offline acceptance test of the trusted Sentry build. Requires an interactive
# Windows desktop. No user-selected repository or network request is involved.
param(
    [switch]$Installer,
    [string]$SevenZip = '7z.exe'
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = Split-Path -Parent $PSScriptRoot
$build = (Resolve-Path -LiteralPath "$root\build").Path
$run = Join-Path $build ("desktop-test-" + [guid]::NewGuid().ToString('N'))
$app = Join-Path $run 'portable'
$temp = Join-Path $run 'temp'
$slow = Join-Path $run 'large fixture'
$small = Join-Path $run 'tiny & local'
$partial = Join-Path $run 'partial'
$process = $null

function Find-SentryControl([string]$Name, [string]$Type = '') {
    $items = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
        [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($item in $items) {
        if ($item.Current.Name -like $Name -and
            (!$Type -or $item.Current.ControlType.ProgrammaticName -eq "ControlType.$Type")) {
            return $item
        }
    }
}

function Wait-SentryControl([string]$Name, [string]$Type = '') {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 15) {
        if ($process.HasExited) { throw 'Desktop exited during test' }
        $process.Refresh()
        $window=[System.Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
        $item = Find-SentryControl $Name $Type
        if ($item -and $item.Current.IsEnabled) { return $item }
        Start-Sleep -Milliseconds 100
    }
    $visible = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
        [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { $_.Current.Name }
    throw "Expected desktop control '$Name' was unavailable. Test window showed $($visible -join ' ')"
}

function Invoke-SentryButton([string]$Name) {
    $button = Wait-SentryControl $Name 'Button'
    $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}

function Select-SentryTab([string]$Name) {
    $button = Wait-SentryControl $Name 'Button'
    $button.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle()
}

function Start-FixtureScan([string]$Path) {
    $inputBox = Wait-SentryControl 'Repository folder' 'Edit'
    $inputBox.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($Path)
    Start-Sleep -Milliseconds 200
    Invoke-SentryButton 'Start scan'
}

function Get-FixtureProcess {
    Get-Process -Name sentry-engine,Sentry -ErrorAction SilentlyContinue |
        Where-Object { $_.Id -ne $process.Id -and $_.Path -in @("$app\Sentry.exe","$app\sentry-engine.exe") }
}

function Assert-FixtureCleanup {
    if (Get-FixtureProcess) { throw 'A desktop helper or parser is still running' }
    if (Get-ChildItem -LiteralPath $temp -Filter 'sentry-scan-*') { throw 'Scan directory left behind' }
}

function Get-ExpectedPayloadHash([string]$Path) {
    if ((Split-Path -Leaf $Path) -ne 'Sentry.exe') {
        return (Get-FileHash -LiteralPath $Path).Hash
    }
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

try {
    New-Item -ItemType Directory -Path $run,$app,$temp,$slow,$small,$partial | Out-Null
    if ($Installer) {
        # Verify the installer payload without changing this account's installation or registry.
        & $SevenZip x "$root\dist\Sentry-Setup-x64.exe" "-o$app" Sentry.exe sentry-engine.exe WebView2Loader.dll Inter-LICENSE.txt | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Installer extraction failed' }
        $payload = @('Sentry.exe','sentry-engine.exe','Inter-LICENSE.txt')
        $release = Join-Path $root 'desktop\src-tauri\target\release'
        if (Test-Path -LiteralPath "$release\WebView2Loader.dll") { $payload += 'WebView2Loader.dll' }
        foreach ($file in $payload) {
            if ((Get-FileHash -LiteralPath "$app\$file").Hash -ne (Get-ExpectedPayloadHash "$release\$file")) {
                throw "Unexpected installer content for $file"
            }
        }
        Write-Output 'PASS Installer contents match the release build'
    } else {
        Expand-Archive -LiteralPath "$root\dist\Sentry-windows-x64.zip" -DestinationPath $app
    }
    # Static text only. Give the automation enough time to observe a live syntax worker.
    $text = "example = 'sample'" + [Environment]::NewLine
    foreach ($n in 1..100) {
        [IO.File]::WriteAllText("$slow\$n.py", ($text * 2000))
    }
    [IO.File]::WriteAllText("$small\sample.txt", "hello " + [char]0x202e + " example")
    [IO.File]::WriteAllText("$small\requirements.txt", 'sentry-example==1.2.3')
    [IO.File]::WriteAllText("$partial\large.txt", ('a' * 1048577))
    $before = (Get-FileHash -LiteralPath "$small\sample.txt").Hash
    $process = Start-Process -FilePath "$app\Sentry.exe" -WorkingDirectory $app -PassThru -WindowStyle Hidden -Environment @{
        TMP = $temp
        TEMP = $temp
        TMPDIR = $temp
        WEBVIEW2_USER_DATA_FOLDER = "$run\profile"
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--force-renderer-accessibility'
    }
    for ($i=0; $i -lt 100; $i++) {
        $process.Refresh()
        if ($process.MainWindowHandle -ne 0) { break }
        Start-Sleep -Milliseconds 150
    }
    if (!$process.MainWindowHandle) { throw 'No Sentry window' }
    $window = [System.Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
    $null = Wait-SentryControl 'ready'
    $null = Wait-SentryControl 'Scan history is off'
    Write-Output 'PASS Engine ready, history disabled'
    Start-FixtureScan $slow
    $null = Wait-SentryControl 'Inspecting files'
    # The frozen runtime uses one bootloader and one engine process before
    # starting a separate syntax worker. Only count this extracted copy.
    for ($i=0; $i -lt 80; $i++) {
        $engines = @(Get-FixtureProcess | Where-Object ProcessName -eq 'sentry-engine')
        if ($engines.Count -ge 3) { break }
        Start-Sleep -Milliseconds 100
    }
    if ($engines.Count -lt 3) { throw 'No live syntax worker observed' }
    if (!(Get-ChildItem -LiteralPath $temp -Filter 'sentry-scan-*')) { throw 'No isolated scan folder observed' }
    Invoke-SentryButton 'Cancel scan'
    $null = Wait-SentryControl 'Scan cancelled.*'
    Assert-FixtureCleanup
    if (Find-SentryControl 'Scan results' 'Button') { throw 'Cancelled report became visible' }
    Write-Output 'PASS Cancelled active parser, no report, no remaining scan processes or scan directory'

    Start-FixtureScan $small
    $null = Wait-SentryControl 'Scan complete'
    $null = Wait-SentryControl '*Bidirectional control character*'
    $null = Wait-SentryControl '*U+202E*'
    if ((Get-FileHash -LiteralPath "$small\sample.txt").Hash -ne $before) { throw 'Fixture changed' }
    Assert-FixtureCleanup
    Write-Output 'PASS Rescan, evidence, input integrity and cleanup'

    Select-SentryTab 'Inventory 2'
    $null = Wait-SentryControl 'sample.txt'
    Select-SentryTab 'Dependencies 1'
    $null = Wait-SentryControl 'sentry-example'
    $null = Wait-SentryControl 'unchecked'
    Write-Output 'PASS Inventory and offline package status'

    Invoke-SentryButton 'New scan'
    Start-FixtureScan $partial
    $null = Wait-SentryControl 'Partial scan'
    $null = Wait-SentryControl 'Skipped 1'
    $null = Wait-SentryControl 'No findings recorded.*'
    Select-SentryTab 'Skipped 1'
    $null = Wait-SentryControl 'large.txt'
    $null = Wait-SentryControl 'file size limit'
    Assert-FixtureCleanup
    Write-Output 'PASS Partial report for an oversized file'

    Invoke-SentryButton 'New scan'
    Start-FixtureScan $slow
    Invoke-SentryButton 'Cancel scan'
    $null = Wait-SentryControl 'Scan cancelled.*'
    Assert-FixtureCleanup
    Invoke-SentryButton 'Scan results'
    $null = Wait-SentryControl 'Partial scan'
    $null = Wait-SentryControl 'Skipped 1'
    Write-Output 'PASS Early cancellation preserves the last completed report'
} finally {
    if ($process -and !$process.HasExited) {
        $process.Refresh()
        $null = $process.CloseMainWindow()
        if (!$process.WaitForExit(4000) -and $process.Path -eq "$app\Sentry.exe") {
            Write-Warning 'Closing only the disposable test process after a window timeout'
            $process.Kill($true)
            $null=$process.WaitForExit(5000)
        }
    }
    if (Test-Path -LiteralPath $run) {
        $actual = (Resolve-Path -LiteralPath $run).Path
        if ((Split-Path -Parent $actual) -ne $build -or
            (Split-Path -Leaf $actual) -notmatch '^desktop-test-[0-9a-f]{32}$') {
            throw 'Unexpected test directory'
        }
        # WebView2 may briefly keep its disposable profile open after window exit.
        for ($i=0; $i -lt 25; $i++) {
            Start-Sleep -Milliseconds 400
            if (!(Test-Path -LiteralPath $actual)) { break }
            try {
                Remove-Item -LiteralPath $actual -Recurse -Force
                break
            } catch {
                if ($i -eq 24) { throw }
            }
        }
    }
}
