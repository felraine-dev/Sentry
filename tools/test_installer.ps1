#Requires -Version 7.4
# Offline per-user tests. Run only against trusted Sentry release artifacts.
[CmdletBinding()]
param([string]$SevenZip = '7z.exe', [switch]$Phase3, [switch]$Desktop)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or ![Environment]::Is64BitProcess) { throw 'Use 64-bit PowerShell on Windows' }
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run these per-user tests without elevation'
}

$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..").Path
$build = New-Item -ItemType Directory -Force -Path "$root\build"
if ($build.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { throw 'Expected a local build directory' }
$runId = [guid]::NewGuid()
$id = $runId.ToString('N')
$work = "$root\build\lifecycle-$id"
$product = "SentryTest-$id"
$bundle = "dev.sentry.inspector.test.$id"
$vendor = "Software\$product"
$registration = "Software\Microsoft\Windows\CurrentVersion\Uninstall\$product"
$links = @("$work\Programs\$product.lnk", "$work\Desktop\$product.lnk")
$profiles = @("$work\Roaming\$bundle", "$work\Local\$bundle")
$default = "$work\Local\$product"
$custom = "$work\Custom location Ω"
$before = "$work\before\nsis-output.exe"
$after = "$work\after\nsis-output.exe"
$previous = if ($Phase3) { "$work\legacy" } else { "$work\current" }
$version = (Get-Content -LiteralPath "$root\desktop\src-tauri\tauri.conf.json" -Raw | ConvertFrom-Json).version

function Invoke-Setup([string]$File, [string]$Options) {
    if (!$File.StartsWith("$work\") -or (Get-Item -LiteralPath $File).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
        throw 'Refusing to execute a setup outside the test run'
    }
    $process = Start-Process -FilePath $File -ArgumentList "/S $Options" -WorkingDirectory $work -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw "Installer exit code $($process.ExitCode) for $File" }
}

function Assert-Shortcuts([string]$Directory) {
    foreach ($link in $links) {
        if (!$Directory) {
            if (Test-Path -LiteralPath $link) { throw "Unexpected shortcut at $link" }
        } else {
            if (![IO.File]::Exists($link)) { throw "Missing shortcut at $link" }
            $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
            if ($shortcut.TargetPath -ne "$Directory\Sentry.exe") { throw "Wrong target for $link" }
        }
    }
}

function Assert-Installed([string]$Directory, [string]$Payload, [string]$Version) {
    $entry = Get-ItemProperty -LiteralPath "HKCU:\$registration"
    if ($entry.DisplayName -ne $product -or $entry.DisplayVersion -ne $Version -or
        $entry.MainBinaryName -ne 'Sentry.exe' -or $entry.InstallLocation.Trim('"') -ne $Directory -or
        $entry.UninstallString -ne ('"{0}\uninstall.exe"' -f $Directory) -or
        (Get-Item -LiteralPath "HKCU:\$vendor\$product").GetValue('') -ne $Directory) {
        throw "Unexpected per-user registration for $Version"
    }
    $files = @(Get-ChildItem -LiteralPath $Payload -Recurse -File -Force)
    $installed = @(Get-ChildItem -LiteralPath $Directory -Recurse -File -Force)
    if ($installed.Count -ne $files.Count + 1 -or ![IO.File]::Exists("$Directory\uninstall.exe")) {
        throw 'Unexpected number of installed files or missing uninstaller'
    }
    foreach ($file in $files) {
        $relative = [IO.Path]::GetRelativePath($Payload, $file.FullName)
        if ((Get-FileHash -LiteralPath "$Directory\$relative").Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
            throw "Installed file mismatch for $relative"
        }
    }
    Write-Output "PASS Registration and $($files.Count) payload hashes for $Version"
}

function Assert-Scan([string]$Directory) {
    $request = @{
        mode = 'scan'; value = "$work\sample"; maxFiles = 20000; seconds = 60
        fileMB = 1; downloadMB = 32; coordinates = @()
    }
    $request | ConvertTo-Json -Compress | Set-Content -LiteralPath "$work\request.json" -Encoding utf8NoBOM
    $params = @{
        FilePath = "$Directory\Sentry.exe"; ArgumentList = '--scan-host'; WorkingDirectory = $Directory
        RedirectStandardInput = "$work\request.json"; RedirectStandardOutput = "$work\result.txt"
        RedirectStandardError = "$work\progress.txt"; WindowStyle = 'Hidden'
    }
    $process = Start-Process @params -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw "Installed scan host exited with $($process.ExitCode)" }
    $summary = Get-Content -LiteralPath "$work\result.txt" -Tail 1 | ConvertFrom-Json
    if ($summary.status -ne 'complete' -or $summary.coverage.files_found -ne 1 -or
        $summary.coverage.text_files_analyzed -ne 1 -or $summary.findings.rule_id -notcontains 'RUN002') {
        throw 'Expected a complete scan with the synthetic Python finding'
    }
    Write-Output 'PASS Installed scan host detected RUN002 in the inert sample'
}

function Assert-Preserved {
    foreach ($profileDir in $profiles) {
        if ([IO.File]::ReadAllText("$profileDir\history.txt") -ne $id) { throw 'Test profile changed' }
    }
}

function Assert-Removed([string]$Directory, [switch]$WithUserFile) {
    Assert-Shortcuts
    if (Test-Path -LiteralPath "HKCU:\$registration") { throw 'Uninstall left an application registration' }
    if ($WithUserFile) {
        if (@(Get-ChildItem -LiteralPath $Directory -Force).Count -ne 1 -or
            [IO.File]::ReadAllText("$Directory\user-note.txt") -ne $id) {
            throw 'Expected only the unrelated user file after uninstall'
        }
    } elseif (Test-Path -LiteralPath $Directory) {
        throw 'Uninstall left the application directory behind'
    }
}

foreach ($key in @($vendor, $registration)) {
    if (Test-Path -LiteralPath "HKCU:\$key") { throw 'Test registration already exists' }
}
$oldTemp = $env:TEMP, $env:TMP, $env:TMPDIR
New-Item -ItemType Directory -Path $work | Out-Null
try {
    $env:TEMP = $env:TMP = $env:TMPDIR = (New-Item -ItemType Directory -Path "$work\temp").FullName
    & "$PSScriptRoot\build_lifecycle_fixture.ps1" -RunId $runId -SevenZip $SevenZip -Phase3:$Phase3
    New-Item -ItemType Directory -Path "$work\Programs","$work\Desktop","$work\sample","$work\Local" | Out-Null
    [IO.File]::WriteAllText("$work\sample\example.py", "def sample(value):`n    exec(value)")

    Invoke-Setup $before
    Assert-Installed $default $previous '0.1.0'
    Assert-Shortcuts $default
    foreach ($profileDir in $profiles) {
        New-Item -ItemType Directory -Path $profileDir | Out-Null
        [IO.File]::WriteAllText("$profileDir\history.txt", $id)
    }
    Write-Output 'PASS First installation and both shortcut targets'

    Invoke-Setup $after '/UPDATE'
    Assert-Installed $default "$work\current" $version
    Assert-Shortcuts $default
    Assert-Preserved
    Assert-Scan $default
    Write-Output 'PASS In-place upgrade preserved both shortcuts and profile markers'
    if ($Desktop) {
        & "$PSScriptRoot\test_desktop.ps1" -LifecycleId $runId
    }

    Invoke-Setup "$default\uninstall.exe"
    Assert-Removed $default
    Assert-Preserved
    Write-Output 'PASS Default uninstall removed the application and preserved profile markers'

    # NSIS requires an unquoted /D argument at the end, including paths with spaces.
    Invoke-Setup $after "/NS /D=$custom"
    Assert-Installed $custom "$work\current" $version
    Assert-Shortcuts
    [IO.File]::Move("$custom\sentry-runtime\tree_sitter_python\_binding.pyd", "$work\held-module.pyd")
    Invoke-Setup $after '/NS'
    Assert-Installed $custom "$work\current" $version
    Assert-Shortcuts
    Assert-Preserved
    Assert-Scan $custom
    Write-Output 'PASS Custom path, no shortcuts and same-version reinstall restored the Python grammar'

    # Only the remapped, unique fixture identity may exercise explicit data removal.
    [IO.File]::WriteAllText("$work\Local\unrelated.txt", $id)
    [IO.File]::WriteAllText("$custom\user-note.txt", $id)
    Invoke-Setup "$custom\uninstall.exe" '/DELETEAPPDATA'
    Assert-Removed $custom -WithUserFile
    foreach ($path in @($profiles) + @("HKCU:\$vendor")) {
        if (Test-Path -LiteralPath $path) { throw "Opt-in uninstall left $path" }
    }
    if ([IO.File]::ReadAllText("$work\Local\unrelated.txt") -ne $id) { throw 'Unrelated data changed' }
    Write-Output 'PASS Opt-in removal cleared test profiles and registration while keeping unrelated files'
} finally {
    $env:TEMP, $env:TMP, $env:TMPDIR = $oldTemp
    # On a failed assertion, clean only this run's initially absent, random leaf keys.
    foreach ($key in @($registration, "$vendor\$product", $vendor)) {
        [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKey($key, $false)
    }
    $dir = Get-Item -LiteralPath $work
    if ($dir.FullName -ne "$root\build\lifecycle-$id" -or $dir.Parent.FullName -ne $build.FullName -or
        $dir.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected lifecycle directory' }
    Remove-Item -LiteralPath $dir.FullName -Recurse -Force
}
