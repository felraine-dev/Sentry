# Windows code signing

**The first beta, 0.2.0, is intentionally unsigned.** Use the [beta release checklist](../RELEASING.md) and skip live signing for this version. The steps below support optional rehearsals and future signed releases. The [Microsoft runtime review](MICROSOFT-RUNTIME.md) still applies to any external distribution.

## Rehearse without credentials

Use only a trusted Sentry checkout and its own build products. Never point release tools at a scanned repository. Complete the [unsigned Windows build](../RELEASING.md#1-prepare-a-trusted-build). Use the same PowerShell 7.4+ session with Rust, Cargo, GCC, `pwsh.exe` and 7-Zip on PATH. Supply `--seven-zip` with the absolute path if needed.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\prepare_signing.py
~~~

The default command requires neither a certificate nor SignTool. For the [upstream comparison](MICROSOFT-RUNTIME.md#reproduce-the-checks), add `--runtime-references` followed by the local Python ZIP and WebView2 NuGet package. Keep the build directory on a trusted local drive. The workflow runs the project's build tools, including the generated NSIS template. It never launches the installer or app.

The [packaging tool](../tools/prepare_signing.py) checks the unsigned files, rebuilds the ZIP and installer under `build\signing`, compares both payloads, and removes the temporary copies. The last successful `rehearsal.json` records the two input hashes, five targets and temporary package hashes. Match the input hashes to `dist\SHA256SUMS.txt` before relying on a previous report. Rebuilding changes timestamps and can change package hashes. Keep the unsigned originals in `dist` unchanged.

| Target | Order and checks |
| --- | --- |
| `sentry-engine.exe` | Use one scanner for both packages. Keep the standalone development CLI out of the release. |
| Portable `Sentry.exe` | Use the verified Cargo executable. Repack the ZIP after signing the scanner and this desktop copy. |
| Installed `Sentry.exe` | Apply Tauri's NSIS bundle marker before signing. Match the result to the unsigned installer payload first. |
| `uninstall.exe` | The [NSIS uninstaller hook](https://nsis.sourceforge.io/Docs/Chapter5.html) captures the generated executable while setup is being compiled. In signing mode it returns the verified signed bytes to NSIS. A hook failure stops compilation. |
| `Sentry-Setup-x64.exe` | Check setup metadata and extracted payload before signing. Check the signature and repeat the payload comparison after signing, then finalize both package checksums. |

The six grammar extensions, Python runtime, WebView2 loader, licenses and source archives retain their reviewed bytes. ZIP recipients verify the signed executables inside the archive and compare the ZIP checksum with a trusted release record.

## Check the signing tools

Use a trusted Windows SDK installation or a private build-tool directory. Keep SignTool and its matching supporting files together and away from package contents. The local review used the x64 tools in [Microsoft.Windows.SDK.BuildTools 10.0.28000.3231](https://www.nuget.org/packages/Microsoft.Windows.SDK.BuildTools/10.0.28000.3231). The tools are excluded from Git and the Sentry packages. Adjust `$tool` for another build machine.

~~~powershell
$tool = (Resolve-Path -LiteralPath .\build\signing-tools\signtool.exe).Path
.\tools\test_signing.ps1 -SignTool $tool
~~~

This smoke test verifies the SDK tool's own embedded signature and timestamp, then exercises rejection cases including the unsigned Sentry setup, a different signer and invalid timestamp URLs. Windows trust checks may contact certificate authorities. No publisher key is used.

## Before approving a live run

- Confirm the legal publisher, certificate provider and timestamp service. The MIT copyright name alone cannot establish the certificate identity. Recheck the identity and thumbprint when renewing a certificate.
- The prepared path supports a certificate accessible through the current user's Windows `My` store, including a compatible hardware-backed provider. A cloud service that needs a separate signing client requires its own integration and review. Keep the private key with the provider. Never pass passwords, tokens or private key files to these scripts or commit them.
- Obtain the approved certificate thumbprint independently. Use the provider's approved HTTPS RFC 3161 endpoint without credentials, a query or a fragment. Live signing sends a timestamp request to that service. Trust and revocation checks may require network access.
- Review the exact checkout, dependency inventory, cached tools, NSIS template and unsigned inputs. Use an isolated build account. Avoid concurrent builds. Keep `build\signing\signed` absent and archive any previous candidate separately.

The following **preflight** checks the local certificate, private key association, validity dates, code signing usage and chain. It does not sign or test the remote timestamp service. The two environment variables below contain public values supplied by the publisher.

~~~powershell
$publisher = $env:SENTRY_SIGNER
$timestamp = $env:SENTRY_TIMESTAMP
.\tools\windows_signature.ps1 -Action Preflight -SignTool $tool -Thumbprint $publisher -TimestampUrl $timestamp
~~~

## Sign only with explicit approval

The following command uses the publisher's key. Run it only after approval for that specific candidate. Passing signing options without `--sign` fails. A normal desktop build stays unsigned.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\prepare_signing.py --sign --sign-tool $tool --thumbprint $publisher --timestamp-url $timestamp
~~~

The [Windows helper](../tools/windows_signature.ps1) uses [Microsoft SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool) with `/sha1` to select the exact certificate. Both the file digest and RFC 3161 timestamp digest use SHA-256. The helper rejects SignTool warnings, checks all signatures under the Authenticode policy and checks the embedded signer and timestamp with [Get-AuthenticodeSignature](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.security/get-authenticodesignature). A failed final check prevents promotion. Earlier signing operations or timestamp requests can still have taken place.

Successful signing stages the setup, portable ZIP and fresh `SHA256SUMS.txt` in `build\signing\signed`. The separate `signed.json` records target hashes for review. No command publishes a release. Keep both reports private.

## Independently verify the exact candidate

On clean Windows 10 and 11 x64 test systems, compare both package hashes with the approved release record. Verify setup before installation. Verify the two portable executables after extraction and the installed app, scanner and uninstaller after setup. For each file, set `$file` to its full path and use the independently confirmed publisher thumbprint and a trusted SDK tool.

~~~powershell
.\tools\windows_signature.ps1 -Action Verify -Path $file -SignTool $tool -Thumbprint $publisher
Get-FileHash -Algorithm SHA256 -LiteralPath $file
~~~

Compare each executable hash with its corresponding entry in `signed.json`. In particular, confirm that the installed uninstaller matches the captured signed copy. Repeat the [installer lifecycle checks](../guides/development.md#windows-installer-lifecycle) with the production identity. A new signed build may still trigger [SmartScreen reputation warnings](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation). Keep Windows security protections enabled.
