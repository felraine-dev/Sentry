#Requires -Version 7.4
# Run after building the private setup. No certificate store access or signing.
param([Parameter(Mandatory)][string]$SignTool)
$ErrorActionPreference = 'Stop'
$tool = (Resolve-Path -LiteralPath $SignTool).Path
$helper = "$PSScriptRoot\windows_signature.ps1"
$setup = "$PSScriptRoot\..\dist\Sentry-Setup-x64.exe"
$publisher = (Get-AuthenticodeSignature -LiteralPath $tool).SignerCertificate.Thumbprint

function Assert-SigningRejected([hashtable]$Options, [string]$Reason) {
    try {
        & $helper @Options | Out-Null
    } catch {
        if ($_.Exception.Message -notmatch $Reason) { throw }
        return
    }
    throw "Unexpected success testing $Reason"
}

# Use the SDK's own signed executable as the positive fixture.
& $helper -SignTool $tool -Thumbprint $publisher -Path $tool
Assert-SigningRejected @{ SignTool=$tool; Thumbprint='0'*40; Path=$tool } 'approved publisher'
Assert-SigningRejected @{ SignTool=$tool; Thumbprint='invalid'; Path=$tool } 'thumbprint'
Assert-SigningRejected @{ SignTool=$setup; Thumbprint=$publisher; Path=$tool } 'Microsoft-signed'
Assert-SigningRejected @{ SignTool=$tool; Thumbprint=$publisher; Path=$setup } 'non-zero exit code|verification failed'
foreach ($bad in 'http://example.invalid', 'https://user@example.invalid', 'https://example.invalid/?key=value') {
    Assert-SigningRejected @{ Action='Preflight'; SignTool=$tool; Thumbprint=$publisher; TimestampUrl=$bad } 'HTTPS timestamp'
}
Write-Output 'PASS Rejected a different publisher, invalid selector, wrong tool, unsigned setup and invalid timestamp URLs'
