#Requires -Version 5.1
# Offline smoke test for the private kit. Never installs, upgrades or removes Sentry.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ManifestSha256,
    [Parameter(Mandatory)][ValidateSet('Windows10','Windows11')][string]$Target,
    [ValidateSet('Development','Disposable')][string]$Environment = 'Development',
    [switch]$Installed,
    [string]$PublisherThumbprint
)
$ErrorActionPreference = 'Stop'
$kit = $PSScriptRoot
$id = [guid]::NewGuid().ToString('N')
$work = Join-Path $kit "work-$id"
$utf8 = New-Object Text.UTF8Encoding($false)

function Assert-Hash([string]$File, [string]$Expected) {
    if ($Expected -notmatch '\A[a-fA-F0-9]{64}\z' -or
        (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Expected) {
        throw "Unexpected hash for $([IO.Path]::GetFileName($File))"
    }
}

function Assert-Publisher([string]$File) {
    $auth = Get-AuthenticodeSignature -LiteralPath $File
    if (!$manifest.signed) {
        if ($auth.Status -ne 'NotSigned') {
            throw 'Unexpected signature state for an unsigned Sentry executable.'
        }
        return
    }
    if ($auth.Status -ne 'Valid' -or $auth.SignatureType -ne 'Authenticode' -or
        !$auth.TimeStamperCertificate -or $auth.SignerCertificate.Thumbprint -ne $PublisherThumbprint) {
        throw 'Publisher or timestamp verification failed.'
    }
}

function Get-WebViewVersion {
    $key = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($base in 'HKLM:\SOFTWARE\WOW6432Node', 'HKCU:\Software') {
        $value = (Get-ItemProperty -LiteralPath "$base\$key" -Name pv -ErrorAction SilentlyContinue).pv
        $version = $null
        if ([version]::TryParse($value, [ref]$version) -and $version -gt [version]'0.0.0.0') {
            return $version.ToString()
        }
    }
}

function Test-ScanHost([string]$Directory) {
    $sample = [IO.Directory]::CreateDirectory("$work\inert & local $([char]937)").FullName
    $file = Join-Path $sample 'example.py'
    [IO.File]::WriteAllText($file, "def sample(value):`n    exec(value)", $utf8)
    $original = (Get-FileHash -LiteralPath $file).Hash
    $request = @{
        mode='scan'; value=$sample; maxFiles=20000; seconds=30
        fileMB=1; downloadMB=32; coordinates=@(); history=$false
    } | ConvertTo-Json -Compress
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = "$Directory\Sentry.exe"
    $start.Arguments = '--scan-host'
    $start.WorkingDirectory = $Directory
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $start.RedirectStandardOutput = $start.RedirectStandardError = $true
    $start.StandardOutputEncoding = $utf8
    $start.EnvironmentVariables['PATH'] = "$env:SystemRoot\System32"
    foreach ($key in 'TEMP','TMP','TMPDIR') { $start.EnvironmentVariables[$key] = $work }
    $process = [Diagnostics.Process]::Start($start)
    try {
        $output = $process.StandardOutput.ReadToEndAsync()
        $errors = $process.StandardError.ReadToEndAsync()
        $bytes = $utf8.GetBytes($request)
        $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
        $process.StandardInput.Close()
        if (!$process.WaitForExit(60000)) {
            $process.Kill()
            throw 'Scan host timed out.'
        }
        if ($process.ExitCode -ne 0 -or !$output.Wait(3000) -or !$errors.Wait(3000)) {
            throw 'Scan host failed or left open pipes.'
        }
        $report = ($output.Result.Trim() -split '\n')[-1] | ConvertFrom-Json
        if ($report.status -ne 'complete' -or $report.coverage.files_found -ne 1 -or
            $report.coverage.text_files_analyzed -ne 1 -or $report.findings.rule_id -notcontains 'RUN002') {
            throw 'Missing scan coverage or RUN002 finding.'
        }
        Assert-Hash $file $original
    } finally {
        $process.Dispose()
    }
}

$manifestPath = Join-Path $kit 'manifest.json'
Assert-Hash $manifestPath $ManifestSha256
$manifest = [IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json
Assert-Hash $PSCommandPath $manifest.runner
if ($manifest.schema -ne 1 -or $manifest.signed -isnot [bool]) { throw 'Unexpected kit format.' }
if ($manifest.signed -and $PublisherThumbprint -notmatch '\A[a-fA-F0-9]{40}\z') {
    throw 'Specify the independently verified publisher thumbprint.'
}
if (!$manifest.signed -and $PublisherThumbprint) { throw 'Cannot validate a publisher on an unsigned kit.' }
$user = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($user.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Use an unelevated standard-user session.'
}
$os = Get-CimInstance -ClassName Win32_OperatingSystem
$build = [int]$os.BuildNumber
if ($os.ProductType -ne 1 -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -or
    ![Environment]::Is64BitProcess -or !$os.Version.StartsWith('10.0.') -or
    ($Target -eq 'Windows10' -and $build -ne 19045) -or ($Target -eq 'Windows11' -and $build -lt 22000)) {
    throw "Expected $Target desktop x64 (Windows 10 target is 22H2). Actual build $build."
}
$variant = if ($Installed) { 'installed' } else { 'portable' }
$result = [ordered]@{
    schema=1; target=$Target; build=$build; revision=(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').UBR
    environment=$Environment; package=$variant; version=$manifest.version; signed=$manifest.signed
    setup=$manifest.setup; zip=$manifest.zip; manifest=$ManifestSha256; utc=[DateTime]::UtcNow.ToString('o')
    webview2=Get-WebViewVersion; status='failed'; stage='packages'
}
$setup = Join-Path $kit 'Sentry-Setup-x64.exe'
$zip = Join-Path $kit 'Sentry-windows-x64.zip'
New-Item -ItemType Directory -Path $work | Out-Null
try {
    Assert-Hash $setup $manifest.setup
    Assert-Hash $zip $manifest.zip
    Assert-Publisher $setup
    $result.stage = 'payload'
    if ($Installed) {
        $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Sentry'
        $entry = Get-ItemProperty -LiteralPath $key
        $app = $entry.InstallLocation.Trim('"')
        if ($entry.DisplayVersion -ne $manifest.version -or $entry.MainBinaryName -ne 'Sentry.exe' -or
            $app -notmatch '^[A-Za-z]:\\' -or $entry.UninstallString -ne ('"{0}\uninstall.exe"' -f $app)) {
            throw 'Expected the per-user Sentry installation for this version.'
        }
        if ($manifest.signed) { Assert-Hash "$app\uninstall.exe" $manifest.uninstaller }
        Assert-Publisher "$app\uninstall.exe"
    } else {
        $app = Join-Path $work 'Sentry portable'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $app)
    }
    $files = @($manifest.$variant.PSObject.Properties)
    $expectedCount = $files.Count + [int]$Installed.IsPresent
    if (@(Get-ChildItem -LiteralPath $app -Recurse -File -Force).Count -ne $expectedCount) {
        throw 'Unexpected package contents.'
    }
    foreach ($item in $files) { Assert-Hash (Join-Path $app $item.Name) $item.Value }
    Assert-Publisher "$app\Sentry.exe"
    Assert-Publisher "$app\sentry-engine.exe"
    $result.stage = 'scanner'
    Test-ScanHost $app
    $result.stage = 'webview2'
    if (!$result.webview2) { throw 'WebView2 is missing. Record the prerequisite case separately.' }
    $result.status = 'passed'
    $result.stage = 'complete'
    $mode = if ($manifest.signed) { 'signed' } else { 'unsigned' }
    Write-Output "PASS $Target build $build, $mode $variant, $($files.Count) payload hashes, WebView2 registration and RUN002"
} finally {
    $dir = Get-Item -LiteralPath $work
    if ($dir.Parent.FullName -ne $kit -or $dir.Name -ne "work-$id" -or
        $dir.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected test workspace.' }
    Remove-Item -LiteralPath $dir.FullName -Recurse -Force
    $path = Join-Path $kit "result-$id.json"
    [IO.File]::WriteAllText($path, ($result | ConvertTo-Json), $utf8)
    Write-Output "Smoke test evidence saved to $path"
}
