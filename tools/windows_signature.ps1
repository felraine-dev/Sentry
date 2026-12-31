#Requires -Version 7.4
# Called by prepare_signing.py and by the local NSIS uninstaller hook.
# Keep publisher choices out of the NSIS script and its command interpreter.
[CmdletBinding()]
param(
    [ValidateSet('Verify', 'Preflight', 'Sign', 'SignUninstaller', 'Capture')]
    [string]$Action = 'Verify',
    [string]$Path,
    [string]$SignTool = $env:SENTRY_SIGNTOOL,
    [string]$Thumbprint = $env:SENTRY_SIGNER,
    [string]$TimestampUrl = $env:SENTRY_TIMESTAMP
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$hook = $Action -in 'Capture', 'SignUninstaller'
if ($hook) {
    if ((Split-Path -Leaf $PSScriptRoot) -ne 'nsis' -or
        (Test-Path -LiteralPath "$PSScriptRoot\uninstall.exe")) {
        throw 'Run the uninstaller hook only in a fresh NSIS staging directory.'
    }
}
if ($Action -ne 'Preflight') {
    $file = Get-Item -LiteralPath $Path
    if ($file.PSIsContainer -or (!$hook -and $file.Extension -ne '.exe') -or
        $file.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
        throw 'Expected an ordinary Windows executable.'
    }
    $Path = $file.FullName
}
if ($hook) {
    # NSIS passes a temporary file. Use an EXE copy for Authenticode and
    # give the verified bytes back to NSIS before it embeds the uninstaller.
    $work = (Split-Path -Parent $PSScriptRoot) + '\'
    if (!$Path.StartsWith($work, [StringComparison]::OrdinalIgnoreCase)) {
        throw "NSIS output must stay in the current staging directory. Received $Path"
    }
    $temporary = $Path
    Copy-Item -LiteralPath $Path -Destination "$PSScriptRoot\uninstall.exe"
    $Path = "$PSScriptRoot\uninstall.exe"
    $file = Get-Item -LiteralPath $Path
    if (!$env:SENTRY_VERSION -or $file.VersionInfo.ProductName -ne 'Sentry' -or
        $file.VersionInfo.ProductVersion -ne $env:SENTRY_VERSION) {
        throw 'NSIS uninstaller product or version mismatch.'
    }
    if ($Action -eq 'Capture') { return }
}

if ($Thumbprint -notmatch '\A[0-9a-fA-F]{40}\z') {
    throw 'Supply the approved 40-digit certificate thumbprint.'
}
if (![IO.Path]::IsPathFullyQualified($SignTool)) { throw 'Specify an absolute SignTool path.' }
$tool = Get-Item -LiteralPath $SignTool
$signature = Get-AuthenticodeSignature -LiteralPath $tool.FullName
if ($tool.Name -ne 'signtool.exe' -or $tool.VersionInfo.OriginalFilename -ne 'signtool.exe' -or
    $signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or
    $signature.SignerCertificate.Subject -notmatch '(^|, )O=Microsoft Corporation(,|$)') {
    throw 'Use a trusted, Microsoft-signed Windows SDK SignTool.'
}

if ($Action -ne 'Verify') {
    if ($Action -eq 'Sign' -and (!$env:SENTRY_VERSION -or
        $file.Name -notin 'Sentry.exe', 'sentry-engine.exe', 'Sentry-Setup-x64.exe' -or
        $file.VersionInfo.ProductName -ne 'Sentry' -or $file.VersionInfo.ProductVersion -ne $env:SENTRY_VERSION)) {
        throw 'Expected a staged Sentry application, scanner or installer of the reviewed version.'
    }
    $uri = $null
    if (![uri]::TryCreate($TimestampUrl, [UriKind]::Absolute, [ref]$uri) -or
        $uri.Scheme -ne 'https' -or !$uri.Host -or $uri.UserInfo -or $uri.Query -or $uri.Fragment) {
        throw 'Specify an approved HTTPS timestamp URL without credentials, query or fragment.'
    }
    # Resolve one approved public identifier, never enumerate or auto-select keys.
    $cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$Thumbprint"
    $now = Get-Date
    $usage = '1.3.6.1.5.5.7.3.3'
    if (!$cert.HasPrivateKey -or $cert.NotBefore -gt $now -or $cert.NotAfter -le $now -or
        $cert.Subject -eq $cert.Issuer -or $usage -notin $cert.EnhancedKeyUsageList.ObjectId) {
        throw 'Expected a current code signing certificate with an accessible private key.'
    }
    $chain = [Security.Cryptography.X509Certificates.X509Chain]::new()
    try {
        $null = $chain.ChainPolicy.ApplicationPolicy.Add([Security.Cryptography.Oid]::new($usage))
        if (!$chain.Build($cert)) { throw 'The code signing certificate chain failed validation.' }
    } finally {
        $chain.Dispose()
    }
    if ($Action -eq 'Preflight') {
        Write-Output "PASS Signing prerequisites for $($cert.Subject)"
        return
    }
    if ((Get-AuthenticodeSignature -LiteralPath $Path).Status -ne 'NotSigned') {
        throw 'Refusing to overwrite an existing or invalid signature.'
    }
    & $tool.FullName sign /s My /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $Path
    if ($LASTEXITCODE -ne 0) { throw 'Signing or timestamping failed.' }
}

# Treat warnings as failures, including the missing timestamp warning from /tw.
& $tool.FullName verify /pa /all /tw /q $Path
if ($LASTEXITCODE -ne 0) { throw 'SignTool verification failed.' }
$result = Get-AuthenticodeSignature -LiteralPath $Path
if ($result.Status -ne 'Valid' -or $result.SignatureType -ne 'Authenticode' -or
    $result.SignerCertificate.Thumbprint -ne $Thumbprint -or !$result.TimeStamperCertificate) {
    throw 'Expected an embedded, timestamped signature from the approved publisher.'
}
if ($Action -eq 'SignUninstaller') {
    Copy-Item -LiteralPath $Path -Destination $temporary -Force
    if ((Get-FileHash -LiteralPath $Path).Hash -ne (Get-FileHash -LiteralPath $temporary).Hash) {
        throw 'Signed uninstaller changed during handoff to NSIS.'
    }
}
Write-Output "PASS Publisher and timestamp on $($file.Name)"
