# Microsoft runtime review for Windows x64

**Decision for Sentry 0.2.0 · Keep the Windows binaries private.** The package contents and notices have been checked. The publisher has yet to confirm the right to pass on the Visual C++ files obtained through Python, or how recipients will agree to the applicable terms. Hold external distribution of both packages, including free previews, until those points are resolved. This release decision leaves [Sentry's MIT license](../LICENSE) unchanged.

## What ships

The review covers the unsigned Windows GNU build. The Rust desktop uses the GNU toolchain. PyInstaller 6.22.3 collects the scanner runtime from the official Windows x64 CPython 3.14.7 installation. The two packages carry the same runtime and third-party notices.

| Component | Evidence and distribution conditions |
| --- | --- |
| Visual C++ | The two files below match the installed Python copies and the [Python.org 3.14.7 x64 embeddable archive](https://www.python.org/downloads/release/python-3147/). Both have file version 14.51.36247.0, valid Microsoft Windows signatures at review time and clear debug and prerelease flags. No Visual C++ redistributable installer is included. |
| Python interpreter and extensions | All 18 top-level native files in `sentry-runtime` match the Python.org archive. The six nested Tree-sitter bindings come from separate wheels. The full Windows Python license, including its [Microsoft conditions](https://github.com/python/cpython/blob/v3.14.7/PC/crtlicense.txt), is in `THIRD-PARTY-NOTICES.txt`. The conditions also address code linked into Windows Python binaries. Removing just the two DLLs would leave that question open. |
| Universal CRT | Windows 10 and 11 supply the [Universal CRT](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment?view=msvc-170). The packages contain no local `ucrtbase.dll` or `api-ms-win-*` copies. |
| WebView2 SDK loader | The x64 loader matches [Microsoft.Web.WebView2 1.0.3800.47](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3800.47). Both packages reproduce its [copyright, conditions and disclaimer](licenses/webview2-LICENSE.txt) and [notice](licenses/webview2-NOTICE.txt). Obtain permission before using Microsoft or contributor names for endorsement. |
| WebView2 Evergreen | Setup uses [Microsoft's online bootstrapper option](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) if the runtime is absent. The portable ZIP needs an existing installation. Neither package contains the bootstrapper or browser runtime. Recheck the applicable terms before embedding either. |

### Reviewed SHA-256 values

| File | SHA-256 |
| --- | --- |
| `Sentry-Setup-x64.exe` | `0fdca5f2ee78d725caafd52d79769528531ed92c0286d9e909ab5a720e8e96af` |
| `Sentry-windows-x64.zip` | `f95f5bbde93c085f06acb84e272e4e86ecc620d162dc3ecf424f05ec8f9f8a41` |
| `VCRUNTIME140.dll` | `d1f4225df2cd877dbf130d5668a021dce3f94118455ff5ec952061c30afc9ce7` |
| `VCRUNTIME140_1.dll` | `a7146c08f89fe5b04541ab507cdb59ff7b44534d4ba3c668a426c6450a03434e` |
| `WebView2Loader.dll` | `86545b66cdb0603bc26b626fb9ad610cb6e71f28d468f5ea66df23b03dda96d5` |

The two package hashes identify the original review samples. The [updated desktop packages](../RELEASE_NOTES.md#install-or-update) have new checksums. The runtime files, loader and notices match the original samples byte for byte.

## What the terms establish

1. **Direct redistribution.** [Microsoft's Visual C++ guidance](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170) ties redistribution of individual binaries and redistributable packages to a qualifying license. Check the actual [edition agreement](https://visualstudio.microsoft.com/license-terms/) and corresponding [2022](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution) or [2026](https://learn.microsoft.com/en-us/visualstudio/releases/2026/redistribution) list. The 2026 list includes Build Tools, covers unmodified files under `VC\redist` with exceptions, and excludes preview components and specified debug folders. A matching filename cannot establish which agreement covers a publisher.
2. **Downstream distribution.** The [2022 Community](https://visualstudio.microsoft.com/license-terms/vs2022-ga-community/) and [2026 Community](https://visualstudio.microsoft.com/license-terms/vs2026-ga-community/) agreements illustrate why the edition matters. Both discuss distribution through others as part of an application, substantial application functionality, protective recipient terms and restrictions on licensing Microsoft source. The 2026 terms also address defense and indemnity, with an exception for claims based solely on the distributable code. Neither example establishes the publisher's eligibility or acceptance.
3. **Python's Windows conditions.** Preserve Microsoft's intellectual property notices, avoid implied endorsement, keep this deployment on Windows and exclude malicious, deceptive or unlawful uses. Python's notice calls for distributors and external end users to agree to protections at least equivalent to Microsoft's. Including the text demonstrates delivery of a notice. It cannot demonstrate agreement. These conditions concern Microsoft's code within the distribution.
4. **Remaining uncertainty.** A [Microsoft Q&A moderator discussing CPython and PyInstaller](https://learn.microsoft.com/en-us/answers/questions/6101650/commercial-redistribution-of-visual-c-runtime-dlls) identifies the same uncertainty about indirect copies. That response is guidance only. No specific Visual Studio or Build Tools license has been confirmed for this publisher. The evidence does not establish that a purchase is required.

## How to resolve the hold

Ask [Microsoft licensing support](https://visualstudio.microsoft.com/vs/support/) or obtain qualified licensing advice. Keep any account information or legal correspondence private. Record the applicable grant, covered publisher and files, reviewed obligations, date and decision in the release record. Check how each delivery channel handles recipient agreement, including ZIP users who never run setup. Test the approved process before checking off [external distribution](../RELEASING.md#4-resolve-before-external-distribution).

### Draft inquiry

> We plan to distribute Sentry, a Windows 10 and 11 x64 desktop application, as a per-user installer and a portable ZIP. We use MIT for our own code. We build the desktop with Rust GNU and package an official CPython 3.14.7 Windows interpreter with PyInstaller 6.22.3. The packages contain unchanged VCRUNTIME140.dll and VCRUNTIME140_1.dll version 14.51.36247.0 from Python.org and include the full Python Windows license. We have not established a separate Visual Studio or Build Tools license for the publisher.
>
> Does the upstream distribution grant cover our redistribution of these DLLs and Microsoft code linked into the interpreter and extension modules? Which terms and file sources apply? If a separate license is necessary, which edition and distribution route would cover this use? What notices, terms and form of agreement are required for external users and downstream distributors of each package, including direct ZIP downloads?

If the answer changes the permitted source, runtime files or packaging, review the inputs again and rerun the Windows build and lifecycle tests. Keep the standalone CLI out of the distribution.

## Reproduce the checks

Run the [normal verification](../RELEASING.md#2-verify-the-candidate) on the trusted build machine. For an independent comparison, place the [Python x64 archive](https://www.python.org/ftp/python/3.14.7/python-3.14.7-embed-amd64.zip) and [WebView2 NuGet package](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3800.47) in the ignored build folders shown below. Keep them compressed. Run from the checkout with the build environment active and 7-Zip on PATH, or supply `--seven-zip` with the tool's absolute path.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\verify_release.py --runtime-references build\microsoft-terms\python-3.14.7-embed-amd64.zip build\redistribution\wv2.nupkg
Get-ChildItem -LiteralPath .\dist\sentry-engine\sentry-runtime -Filter 'VCRUNTIME*.dll' |
    ForEach-Object { Get-AuthenticodeSignature -LiteralPath $_.FullName } |
    Select-Object Path, Status, SignerCertificate
~~~

The [verifier](../tools/verify_release.py) checks each archive's pinned SHA-256 before parsing it in memory. The Python digest comes from the release page. The NuGet digest records the package reviewed here. The comparison runs offline. Normal verification without these archives still checks the [reviewed inventory](x86_64-pc-windows-gnu.json), local runtime, notice contents, installer settings and both payloads. Check signatures separately on Windows. Revisit the terms whenever the publisher, distribution method, toolchain or runtime changes.
