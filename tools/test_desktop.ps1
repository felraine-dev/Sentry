#Requires -Version 7.4
# Offline by default. The optional GitHub sample must be an authorized public
# repository. No OSV queries. Requires an interactive Windows desktop.
param(
    [switch]$Installer,
    [guid]$LifecycleId,
    [switch]$CrashRecovery,
    [switch]$Scale,
    [string]$SevenZip = '7z.exe',
    [ValidatePattern('^[a-zA-Z0-9-]{1,39}/[a-zA-Z0-9_.-]{1,100}$')]
    [string]$GitHubSample,
    [ValidateSet('Standard','Deep','Large repository')]
    [string]$GitHubProfile = 'Standard',
    [ValidateRange(1,1050000)]
    [int]$MinimumGitHubEntries = 1,
    [switch]$RequireCompleteText
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
# Only interact with windows owned by this disposable test process.
Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class SentryTestWindow {
    delegate bool EnumProc(IntPtr h, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc callback, IntPtr data);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder name, int length);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, string text);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, StringBuilder text);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
    static void Verify(IntPtr h, uint pid) {
        uint owner;
        if (h == IntPtr.Zero || GetWindowThreadProcessId(h, out owner)==0 || owner != pid)
            throw new InvalidOperationException("Not a test window");
    }
    // Tao also has a top-level event target. Process.MainWindowHandle can
    // select it instead of the WebView host after a change in window order.
    static bool IsAppWindow(IntPtr h, uint pid) {
        uint owner;
        if (GetWindowThreadProcessId(h, out owner)==0 || owner != pid) return false;
        var name = new StringBuilder(64);
        return GetClassName(h,name,name.Capacity)>0 && name.ToString()=="Tauri Window";
    }
    public static IntPtr FindApp(uint pid) {
        IntPtr found = IntPtr.Zero;
        EnumWindows((h, data) => {
            if (!IsAppWindow(h,pid)) return true;
            found = h;
            return false;
        },IntPtr.Zero);
        return found;
    }
    public static void Background(IntPtr h, uint pid) {
        // HWND_BOTTOM, no activation, resize or movement. Reproduce the
        // ordering change without touching any other application's windows.
        if (!IsAppWindow(h,pid) || !SetWindowPos(h,(IntPtr)1,0,0,0,0,0x13))
            throw new InvalidOperationException("Could not background the test window");
    }
    public static void CloseApp(IntPtr h, uint pid) {
        if (!IsAppWindow(h,pid) || !PostMessage(h,0x0010,IntPtr.Zero,IntPtr.Zero)) // WM_CLOSE
            throw new InvalidOperationException("Could not request a normal test window close");
    }
    public static void SetPath(IntPtr h, uint pid, string path) {
        Verify(h,pid);
        // Replace the selection as a user edit, so the shell updates its
        // filename model as well as the visible edit control.
        SendMessage(h,0x00B1,IntPtr.Zero,(IntPtr)(-1)); // EM_SETSEL
        SendMessage(h,0x00C2,(IntPtr)1,path); // EM_REPLACESEL
        var check = new StringBuilder(path.Length+2);
        SendMessage(h,0x000D,(IntPtr)check.Capacity,check); // WM_GETTEXT
        if (check.ToString()!=path) throw new InvalidOperationException("Unexpected fixture path");
    }
    public static void Click(IntPtr h, uint pid) {
        Verify(h,pid);
        if (!PostMessage(h,0x00F5,IntPtr.Zero,IntPtr.Zero)) // BM_CLICK
            throw new InvalidOperationException("Could not press dialog button");
    }
}
"@
$root = Split-Path -Parent $PSScriptRoot
$build = (Resolve-Path -LiteralPath "$root\build").Path
$run = Join-Path $build ("desktop-test-" + [guid]::NewGuid().ToString('N'))
$app = Join-Path $run 'portable'
$temp = Join-Path $run 'temp'
$scanRoot = Join-Path $temp 'dev.sentry.inspector-scans'
$slow = Join-Path $run 'large fixture'
$small = Join-Path $run 'tiny & local'
$partial = Join-Path $run 'partial'
$process = $null
$appWindow = [IntPtr]::Zero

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

function Wait-SentryControl([string]$Name, [string]$Type = '', [int]$Seconds = 15) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $Seconds) {
        if ($process.HasExited) { throw 'Desktop exited during test' }
        $item = Find-SentryControl $Name $Type
        if ($item -and $item.Current.IsEnabled) { return $item }
        Start-Sleep -Milliseconds 100
    }
    if ($Seconds -gt 15) { throw "Expected '$Name' during the extended desktop test" }
    $visible = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
        [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { $_.Current.Name }
    throw "Expected desktop control '$Name' was unavailable. Test window showed $($visible -join ' ')"
}

function Invoke-SentryButton([string]$Name) {
    $button = Wait-SentryControl $Name 'Button'
    $action = $null
    if ($button.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$action)) {
        $action.Invoke()
    } elseif ($button.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$action)) {
        # WebView2 can expose buttons with aria-haspopup as expandable controls.
        $action.Expand()
    } else {
        throw "Unsupported action for $Name ($($button.GetSupportedPatterns().ProgrammaticName))"
    }
}

function Select-SentryTab([string]$Name) {
    $button = Wait-SentryControl $Name 'Button'
    $button.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle()
}

function Get-SentrySnapshotCounts([string[]]$Labels) {
    # WebView2 can expose each number and each separator as a distinct text node.
    # Only return numeric totals, never repository content or the raw window text.
    $summary = $Labels -join ' '
    if ($summary -notmatch "$GitHubProfile\s*·\s*([\d.,\s]+) files?\s*·\s*([\d.,\s]+) folders?\s*·\s*(\d+)\s*analyzed as text") {
        throw 'Unexpected scan profile or snapshot coverage summary'
    }
    $files = [int]($Matches[1] -replace '\D','')
    $folders = [int]($Matches[2] -replace '\D','')
    $analyzed = [int]$Matches[3]
    if (!$files -or $Labels -notcontains "Inventory $files" -or ($files + $folders) -lt $MinimumGitHubEntries) {
        throw 'GitHub inventory does not match the expected coverage'
    }
    if ($summary -match 'Reached the (combined file and folder|file) limit|Analysis reached its time limit|Inspection stopped early') {
        throw 'GitHub traversal stopped early'
    }
    $skipped = $Labels -match '^Skipped \d+$'
    if ($skipped.Count -ne 1) { throw 'Expected a skipped entry count' }
    if ($RequireCompleteText -and ($analyzed -ne $files -or $skipped[0] -ne 'Skipped 0' -or
        $Labels -notcontains 'Scan complete')) {
        throw "Expected full text coverage. Analyzed $analyzed of $files files. $($skipped[0])."
    }
    $findings = $Labels -match '^Findings \d+$'
    if ($findings.Count -ne 1) { throw 'Expected a finding count' }
    return "$files files, $folders folders, $analyzed analyzed as text, $($skipped[0]), $($findings[0])"
}

function Wait-SentrySnapshot {
    # Download and analysis have independent timers. Include a desktop startup margin.
    $seconds = @{'Standard'=150; 'Deep'=930; 'Large repository'=2730}[$GitHubProfile]
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $nextUpdate = 15
    while ($timer.Elapsed.TotalSeconds -lt $seconds) {
        Start-Sleep -Milliseconds 750
        if ($process.HasExited) { throw 'Desktop exited during GitHub scan' }
        # Read one view of the live WebView, even after window order changes.
        $labels = @($window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { $_.Current.Name })
        if ($labels -contains 'GitHub snapshot details' -and ($labels -match '^Inventory \d+$')) {
            $timer.Stop()
            $counts = Get-SentrySnapshotCounts $labels
            Write-Output "$GitHubProfile in $($timer.ElapsedMilliseconds) ms, $counts"
            return
        }
        if ($labels -contains 'Dismiss cancellation') {
            throw 'The GitHub test scan was cancelled before the coverage check'
        }
        if ($labels -contains 'Dismiss') {
            # Report the failing stage without dumping untrusted window text.
            foreach ($reason in @('combined file and folder limit','ZIP index','expanded snapshot',
                'download limit','stopped responding','timed out','invalid or incomplete inventory',
                'could not validate','memory','temporary disk space','could not connect','scanner stopped')) {
                if ($labels -like "*$reason*") { throw "GitHub scan failed ($reason)" }
            }
            throw 'The desktop displayed an error during the GitHub scan'
        }
        if ($timer.Elapsed.TotalSeconds -ge $nextUpdate) {
            $nextUpdate += 30
            foreach ($label in $labels) {
                if ($label -match '^([\d.,\s]+ archive entries checked|[\d.,\s]+ of [\d.,\s]+ files inventoried|[\d.,\s]+ [KMG]iB received)') {
                    Write-Output "GitHub scan progress $($Matches[1])"
                    break
                }
            }
        }
    }
    throw 'GitHub scan exceeded the profile timeout'
}

function Wait-ReportDialog {
    $pidFilter = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $process.Id)
    $classFilter = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ClassNameProperty, '#32770')
    for ($i=0; $i -lt 120; $i++) {
        $windows = [System.Windows.Automation.AutomationElement]::RootElement.FindAll(
            [System.Windows.Automation.TreeScope]::Children, $pidFilter)
        foreach ($candidate in $windows) {
            $dialogs=$candidate.FindAll([System.Windows.Automation.TreeScope]::Subtree, $classFilter)
            foreach ($modal in $dialogs) {
                if ($modal.Current.ProcessId -eq $process.Id -and $modal.Current.Name -eq 'Export Sentry report') {
                    return $modal
                }
            }
        }
        Start-Sleep -Milliseconds 100
    }
    throw "Native report save dialog did not open. Windows $($windows.Current.Name) dialogs $($dialogs.Current.Name)"
}

function Get-DialogControl($Dialog, [string]$Id) {
    $condition = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::AutomationIdProperty, $Id)
    $type = if ($Id -eq '1001') { 'Edit' } else { 'Button' }
    for ($i=0; $i -lt 50; $i++) {
        $items = $Dialog.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
        foreach ($item in $items) {
            if ($item.Current.ClassName -eq $type -and $item.Current.IsEnabled) {
                return [IntPtr]$item.Current.NativeWindowHandle
            }
        }
        Start-Sleep -Milliseconds 100
    }
    throw "Save dialog $type control $Id was unavailable"
}

function Save-FixtureReport([ValidateSet('txt','json')]$Extension, [switch]$Cancel) {
    Invoke-SentryButton 'Export report'
    if ($Extension -eq 'json') {
        $radio = Wait-SentryControl 'JSON*' 'RadioButton'
        $radio.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
    }
    Invoke-SentryButton 'Save as*'
    $dialog = Wait-ReportDialog
    if ($Cancel) {
        [SentryTestWindow]::Click((Get-DialogControl $dialog '2'), $process.Id)
        Invoke-SentryButton 'Close export'
        if (Find-SentryControl 'Report saved') { throw 'Cancellation was reported as a successful save' }
        return
    }
    $path = Join-Path $run "saved fixture.$Extension"
    # Wait for the common dialog to finish populating its suggested filename.
    Start-Sleep -Milliseconds 900
    $field = Get-DialogControl $dialog '1001'
    [SentryTestWindow]::SetPath($field, $process.Id, $path)
    Start-Sleep -Milliseconds 250
    [SentryTestWindow]::Click((Get-DialogControl $dialog '1'), $process.Id)
    $null = Wait-SentryControl 'Report saved'
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
        $created = Get-ChildItem -LiteralPath $run -File -Recurse | Where-Object { $_.Name -match 'Sentry-report|saved fixture' }
        throw "Unexpected output location. Test exports $($created.FullName)"
    }
    return [IO.File]::ReadAllText($path)
}

function Start-FixtureScan([string]$Path) {
    $inputBox = Wait-SentryControl 'Repository folder' 'Edit'
    $inputBox.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($Path)
    Start-Sleep -Milliseconds 200
    Invoke-SentryButton 'Start scan'
}

function Set-FixtureFileCount([int]$Count) {
    $field = Wait-SentryControl 'File count*' 'Spinner'
    $pattern = $null
    if ($field.TryGetCurrentPattern([System.Windows.Automation.RangeValuePattern]::Pattern, [ref]$pattern)) {
        $pattern.SetValue([double]$Count)
    } else {
        $field.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue([string]$Count)
    }
    Start-Sleep -Milliseconds 200
}

function Get-FixtureProcess {
    Get-Process -Name sentry-engine,Sentry -ErrorAction SilentlyContinue |
        Where-Object { $_.Id -ne $process.Id -and $_.Path -in @("$app\Sentry.exe","$app\sentry-engine.exe") }
}

function Assert-FixtureCleanup {
    if (Get-FixtureProcess) { throw 'A desktop helper or parser is still running' }
    if (Get-ChildItem -LiteralPath $scanRoot -Filter 'sentry-scan-*' -Force) { throw 'Scan directory left behind' }
}

function Assert-SentryShutdown {
    if ($process.HasExited) { throw 'Sentry exited before the test requested shutdown' }
    [SentryTestWindow]::Background($appWindow, $process.Id)
    $process.Refresh()
    if ($process.MainWindowHandle -ne $appWindow) {
        Write-Output 'Windows selected a different main window. Closing the verified Sentry window.'
    }
    $timer = [Diagnostics.Stopwatch]::StartNew()
    [SentryTestWindow]::CloseApp($appWindow, $process.Id)
    if (!$process.WaitForExit(4000)) { throw 'Sentry did not exit within four seconds of closing the window' }
    if ($process.ExitCode -ne 0) { throw "Sentry exited with code $($process.ExitCode)" }
    Assert-FixtureCleanup
    Write-Output "PASS Normal window shutdown in $($timer.ElapsedMilliseconds) ms, exit code 0"
}

function Start-IsolatedDesktop {
    $script:process = Start-Process -FilePath "$app\Sentry.exe" -WorkingDirectory $app -PassThru -WindowStyle Hidden -Environment @{
        TMP = $temp
        TEMP = $temp
        TMPDIR = $temp
        WEBVIEW2_USER_DATA_FOLDER = Join-Path $run ("profile-" + [guid]::NewGuid().ToString('N'))
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--force-renderer-accessibility'
    }
    for ($i=0; $i -lt 100; $i++) {
        if ($process.HasExited) { throw 'Desktop exited during startup' }
        $script:appWindow = [SentryTestWindow]::FindApp($process.Id)
        if ($appWindow -ne [IntPtr]::Zero) { break }
        Start-Sleep -Milliseconds 150
    }
    if ($appWindow -eq [IntPtr]::Zero) { throw 'No Sentry window' }
    $script:window = [System.Windows.Automation.AutomationElement]::FromHandle($appWindow)
    $null = Wait-SentryControl 'ready'
    $version = (Get-Content -LiteralPath "$root\desktop\package.json" -Raw | ConvertFrom-Json).version
    $null = Wait-SentryControl "Sentry Desktop · v$version"
    $null = Wait-SentryControl 'Scan history is off'
    Select-SentryTab 'Standard'
}

function Stop-InterruptedFixture {
    Start-FixtureScan $slow
    $null = Wait-SentryControl 'Inspecting files'
    if ($process.HasExited -or $process.Path -ne "$app\Sentry.exe" -or
        (Split-Path -Parent $run) -ne $build -or (Split-Path -Leaf $run) -notmatch '^desktop-test-[0-9a-f]{32}$') {
        throw 'Expected the isolated test executable'
    }
    # Simulate sudden process loss. Do not kill the children ourselves.
    $process.Kill()
    if (!$process.WaitForExit(5000)) { throw 'Test process still alive' }
    for ($i=0; $i -lt 50 -and (Get-FixtureProcess); $i++) { Start-Sleep -Milliseconds 100 }
    if (Get-FixtureProcess) { throw 'Scan helpers survived the interrupted desktop' }
}

function Test-StartupRecovery {
    Stop-InterruptedFixture
    $abandoned = @(Get-ChildItem -LiteralPath $scanRoot -Filter 'sentry-scan-*' -Directory)
    if ($abandoned.Count -ne 1) { throw 'Expected one abandoned scan after interruption' }
    $folder = $abandoned[0].FullName
    $legacy = (New-Item -ItemType Directory -Path "$temp\sentry-scan-legacy").FullName
    $sentinel = Join-Path $legacy 'keep.txt'
    [IO.File]::WriteAllText($sentinel, 'untouched')
    $link = Join-Path $folder 'work\redirect'
    $null = New-Item -ItemType Junction -Path $link -Target $legacy
    Start-IsolatedDesktop
    # Even with an unsafe leftover present, another scan must be able to start.
    Stop-InterruptedFixture
    if ([IO.File]::ReadAllText($sentinel) -ne 'untouched' -or
        (Get-Item -LiteralPath $link).LinkType -ne 'Junction' -or
        !(Test-Path -LiteralPath "$folder\owner.v1")) { throw 'Recovery failed to preserve a junction boundary' }
    [IO.Directory]::Delete($link, $false)
    if (@(Get-ChildItem -LiteralPath $scanRoot -Filter 'sentry-scan-*' -Directory).Count -ne 2) {
        throw 'Expected both interrupted scans to be available for recovery'
    }
    Start-IsolatedDesktop
    for ($i=0; $i -lt 100; $i++) {
        if (!(Get-ChildItem -LiteralPath $scanRoot -Filter 'sentry-scan-*' -Force)) { break }
        Start-Sleep -Milliseconds 100
    }
    Assert-FixtureCleanup
    if ([IO.File]::ReadAllText($sentinel) -ne 'untouched') { throw 'Unmarked directory was changed' }
    Write-Output 'PASS Restart recovered two interrupted scans, respected a junction and protected unmarked files'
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
    if ($LifecycleId) {
        # Reuse the verified installation owned by test_installer.ps1. The
        # desktop suite still owns and removes only its own fixtures.
        if ($Installer) { throw 'Select only one package to test' }
        $id = $LifecycleId.ToString('N')
        $app = "$build\lifecycle-$id\Local\SentryTest-$id"
        $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SentryTest-$id"
        if ((Get-ItemPropertyValue -LiteralPath $key -Name InstallLocation) -ne ('"{0}"' -f $app)) {
            throw 'Expected a registered lifecycle test installation'
        }
    } elseif ($Installer) {
        # Verify the installer payload without changing this account's installation or registry.
        & $SevenZip x "$root\dist\Sentry-Setup-x64.exe" "-o$app" Sentry.exe sentry-engine.exe WebView2Loader.dll LICENSE.txt Inter-LICENSE.txt 'THIRD-PARTY-*' 'sentry-runtime\*' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Installer extraction failed' }
    }
    if ($Installer -or $LifecycleId) {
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
    if ((Get-FileHash -LiteralPath "$app\LICENSE.txt").Hash -ne (Get-FileHash -LiteralPath "$root\LICENSE").Hash) {
        throw 'Sentry license mismatch'
    }
    foreach ($name in @('THIRD-PARTY-NOTICES.txt', 'THIRD-PARTY-SOURCES.zip')) {
        if ((Get-FileHash -LiteralPath "$app\$name").Hash -ne (Get-FileHash -LiteralPath "$root\build\release\$name").Hash) {
            throw "Unexpected release material for $name"
        }
    }
    Write-Output 'PASS Sentry license, third-party notices and MPL source archive match their inputs'
    & "$PSScriptRoot\verify_runtime.ps1" -AppDirectory $app
    # Static text only. Give the automation enough time to observe a live syntax worker.
    $text = "example = 'sample'" + [Environment]::NewLine
    foreach ($n in 1..100) {
        [IO.File]::WriteAllText("$slow\$n.py", ($text * 2000))
    }
    # A signal beyond several matching windows must survive the whole desktop pipeline.
    [IO.File]::WriteAllText("$small\sample.txt", ('x' * 70000) + [char]0x202e + " example")
    [IO.File]::WriteAllText("$small\requirements.txt", 'sentry-example==1.2.3')
    [IO.File]::WriteAllText("$partial\large.txt", ('a' * 1048577))
    # Generate before starting the WebView so the UI test can keep polling
    # accessibility controls without pausing for a large filesystem write.
    $many = Join-Path $run 'paged fixture'
    $number = if ($Scale) { 100000 } else { 201 }
    for ($i=0; $i -lt $number; $i++) {
        if ($i % 1000 -eq 0) {
            $batch = [IO.Directory]::CreateDirectory("$many\batch-$i").FullName
        }
        [IO.File]::WriteAllText("$batch\entry-$i.txt", 'demo')
    }
    Write-Output "Created $number synthetic files"
    $before = (Get-FileHash -LiteralPath "$small\sample.txt").Hash
    Start-IsolatedDesktop
    if ($CrashRecovery) { Test-StartupRecovery }
    Write-Output 'PASS Engine ready, history disabled'
    Start-FixtureScan $slow
    $null = Wait-SentryControl 'Inspecting files'
    # The installed runtime has one scanner and one isolated parser process.
    # Only count this extracted copy.
    for ($i=0; $i -lt 80; $i++) {
        $engines = @(Get-FixtureProcess | Where-Object ProcessName -eq 'sentry-engine')
        if ($engines.Count -ge 2) { break }
        Start-Sleep -Milliseconds 100
    }
    if ($engines.Count -lt 2) { throw 'No live syntax worker observed' }
    if (!(Get-ChildItem -LiteralPath $scanRoot -Directory -Filter 'sentry-scan-*')) { throw 'No isolated scan folder observed' }
    Invoke-SentryButton 'Cancel scan'
    $null = Wait-SentryControl 'Scan cancelled.*'
    Assert-FixtureCleanup
    if (Find-SentryControl 'Scan results' 'Button') { throw 'Cancelled report became visible' }
    Write-Output 'PASS Cancelled active parser, no report, no remaining scan processes or scan directory'

    Start-FixtureScan $small
    $null = Wait-SentryControl 'Scan complete'
    $null = Wait-SentryControl '*Bidirectional control character*'
    $null = Wait-SentryControl '*U+202E*'
    $null = Wait-SentryControl 'Skipped 0' 'Button'
    if ((Get-FileHash -LiteralPath "$small\sample.txt").Hash -ne $before) { throw 'Fixture changed' }
    Assert-FixtureCleanup
    Write-Output 'PASS Rescan, long-line evidence, complete coverage, input integrity and cleanup'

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

    # An extra inert fixture exercises redaction and partial coverage together.
    $secret = 'ghp_' + ('Z' * 36)
    [IO.File]::WriteAllText("$partial\README.md", "Synthetic credential $secret")
    Invoke-SentryButton 'New scan'
    Start-FixtureScan $partial
    $null = Wait-SentryControl 'Partial scan'
    $null = Wait-SentryControl '*SEC001*'
    # A fresh scan would see three files. Export must retain the two-file snapshot.
    [IO.File]::WriteAllText("$partial\later.txt", 'added after scan')
    Save-FixtureReport txt -Cancel
    $textReport = Save-FixtureReport txt
    $jsonReport = Save-FixtureReport json
    foreach ($content in @($textReport,$jsonReport)) {
        if ($content.Contains($secret) -or $content.Contains($run) -or $content.Contains($run.Replace('\','\\'))) {
            throw 'Sensitive data was present in an export'
        }
        foreach ($expected in @('SEC001','file_size_limit','Zero findings cannot establish repository safety')) {
            if (!$content.Contains($expected)) { throw "Missing report detail $expected" }
        }
    }
    $parsed = $jsonReport | ConvertFrom-Json -AsHashtable
    if ($parsed.status -ne 'partial' -or $parsed.schema_version -ne '1.1' -or
        $parsed.inventory.files.Count -ne 2 -or $parsed.coverage.skipped_entries -ne 1 -or
        !$textReport.Contains('PARTIAL')) { throw 'Export coverage or schema mismatch' }
    Assert-FixtureCleanup
    Write-Output 'PASS Native export cancellation, text, JSON, partial coverage and redaction'

    Invoke-SentryButton 'New scan'
    Invoke-SentryButton 'Scan limits'
    Set-FixtureFileCount 1
    Start-FixtureScan $small
    $null = Wait-SentryControl '*Reached the file limit of 1.*'
    Invoke-SentryButton 'Adjust scan limits'
    $box = Wait-SentryControl 'Repository folder' 'Edit'
    if ($box.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value -ne $small) {
        throw 'The file limit action lost the original target'
    }
    Set-FixtureFileCount 50000
    Invoke-SentryButton 'Start scan'
    $null = Wait-SentryControl 'Scan complete'
    $null = Wait-SentryControl 'Inventory 2'
    Assert-FixtureCleanup
    Write-Output 'PASS File limit, target retention and bounded rescan'

    Invoke-SentryButton 'New scan'
    foreach ($choice in @(@('Large repository',500000),@('Standard',20000),@('Deep',100000))) {
        Select-SentryTab $choice[0]
        Start-Sleep -Milliseconds 250
        $field = Wait-SentryControl 'File count*' 'Spinner'
        $value = $field.GetCurrentPattern([System.Windows.Automation.RangeValuePattern]::Pattern).Current.Value
        if ($value -ne $choice[1]) { throw "Incorrect file budget for $($choice[0])" }
    }
    Write-Output 'PASS Large repository, Standard and Deep profile controls'
    $elapsed = [Diagnostics.Stopwatch]::StartNew()
    Start-FixtureScan $many
    $null = Wait-SentryControl "Inventory $number" 'Button' -Seconds 640
    $elapsed.Stop()
    $null = Wait-SentryControl 'Scan complete'
    Select-SentryTab "Inventory $number"
    Invoke-SentryButton 'Next'
    $null = Wait-SentryControl 'Previous' 'Button'
    $search = Wait-SentryControl 'Search rows' 'Edit'
    $needle = "entry-$($number - 1).txt"
    $search.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($needle)
    $null = Wait-SentryControl '1*1 matching rows'
    $null = Wait-SentryControl "*/$needle"
    Assert-FixtureCleanup
    Write-Output "PASS Deep scan of $number files in $($elapsed.ElapsedMilliseconds) ms, paging and search"

    if ($GitHubSample) {
        Invoke-SentryButton 'New scan'
        Select-SentryTab $GitHubProfile
        Select-SentryTab 'GitHub URL'
        $box = Wait-SentryControl 'Public GitHub URL' 'Edit'
        $box.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue("https://github.com/$GitHubSample")
        Start-Sleep -Milliseconds 200
        Invoke-SentryButton 'Start scan'
        Wait-SentrySnapshot
        Assert-FixtureCleanup
        Write-Output 'PASS Public snapshot and cleanup'
    }
    Assert-SentryShutdown
} finally {
    # Only a failed test can reach cleanup with a live process. A forced
    # cleanup must never count as a successful shutdown test.
    if ($process -and !$process.HasExited) {
        try { [SentryTestWindow]::CloseApp($appWindow, $process.Id) }
        catch { Write-Warning 'Could not close the disposable test window normally' }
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
