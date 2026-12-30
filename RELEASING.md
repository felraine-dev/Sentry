# Windows release checklist

The current build is a **private, unsigned 0.1.0 preview**. The tests below verify build contents. Publishing, selecting a license for Sentry, signing and changing the repository's visibility are separate decisions.

## 1. Prepare a trusted build

Use a clean Sentry checkout on Windows x64. Run the build as a standard user from the repository root, outside any untrusted folder. Start with the [Python setup](README.md#run-from-powershell), the [Windows scanner prerequisites](README.md#build-and-validate-the-windows-x64-sidecar) and the [desktop toolchain](README.md#build-from-this-trusted-checkout). Use PowerShell 7.4 or later, Node 24, 7-Zip and Rust with its standard library copyright documentation installed.

The reviewed Windows GNU environment uses CPython 3.14.7, packaging 26.4, PyInstaller 6.22.3, Rust 1.101.0, GCC 16.2.0 and MinGW-w64 14.0.0. The full [review inventory](release/x86_64-pc-windows-gnu.json) binds the lockfiles, Python package versions and native scanner hashes. Keep the trusted toolchain and build caches separate from inspected repositories.

~~~powershell
.\.venv\Scripts\python.exe -I -B -m pytest -q -rs
.\.venv\Scripts\python.exe -I -B tools\build_sidecar.py
.\.venv\Scripts\python.exe -I -B tools\validate_sidecar.py
npm --prefix desktop ci
.\tools\build_desktop.ps1 -Installer
~~~

The build runs frontend and native tests and writes both private packages and `dist\SHA256SUMS.txt`. It can fetch locked dependencies and installer tools on a fresh checkout. The notice generator uses locally cached inputs. Run `tools\build_sidecar.py` in the same checkout first so the PyInstaller tables describe the scanner being packaged.

If the inventory changes, compare `build\release\inventory.json` with the target's reviewed JSON in `release`. The `notices_sha256` field covers the full generated notice text, including the source hashes. Compare `build\release\candidate.txt` against the last reviewed notices. Check the actual source, license text, source obligations and affected DLLs. Update the tracked inventory only after reviewing the differences. A new toolchain such as MSVC needs its own review. The optional `-Development` switch marks unmatched inventories in the notices for internal testing. Verification for distribution rejects them.

## 2. Verify the candidate

Run against the unsigned artifacts before signing. The installer check uses 7-Zip for inspection. It never installs the production executable. If 7z.exe is outside PATH, pass `--seven-zip` to the verifier and `-SevenZip` to the lifecycle test with the absolute path to the trusted tool.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\verify_release.py
cargo test --locked --manifest-path desktop\src-tauri\Cargo.toml -- --include-ignored
.\tools\test_installer.ps1 -Desktop
~~~

Add `-Phase3` to the last command when the archived, pinned Phase 3 setup file is available. The [lifecycle suite](README.md#windows-installer-lifecycle) uses disposable installations and synthetic version numbers. It cannot certify a production upgrade between two releases with the same version.

The verifier checks the version labels, rebuilds notices from reviewed inputs, compares both SHA-256 values and verifies the complete application file list and contents in both packages. It checks the NSIS plugin DLLs against the local bundler and accounts for Tauri's bundle marker in Sentry.exe. Checksums detect changes relative to local inputs. Review the origin and integrity of those inputs separately.

Only the two Windows desktop packages are candidates. Keep the CLI, individual DLLs, development and staging folders, source trees under build, logs, scans and benchmarks out of the release. The standalone CLI lacks its own accompanying notice bundle.

## 3. Check redistribution

| Area | Material and checks |
| --- | --- |
| Desktop interface | The npm lockfile supplies the production dependency list. Include React, React DOM, Scheduler, the Tauri API, Lucide with Feather attribution, Inter, Tailwind and Vite's injected helper. Keep the original Inter license file with both packages. |
| Rust and SQLite | The generator checks Windows Cargo archives against Cargo.lock, including build dependencies conservatively. It includes crate notices, Rust standard library attribution and the bundled [SQLite public domain statement](https://sqlite.org/copyright.html). The set is broader than the linked program. |
| MPL 2.0 | [Section 3.2](https://www.mozilla.org/en-US/MPL/2.0/#distribution-of-executable-form) covers availability of the corresponding source and recipient notification. Include the unmodified cssparser, cssparser-macros, dtoa-short, option-ext and selectors archives. The generator compares source files with the archives and records SHA-256 values in the notice. Reassess any patch or new covered component. |
| Scanner | Include CPython's Windows LICENSE.txt, [incorporated software acknowledgements](https://docs.python.org/3.14/license.html), packaging and Tree-sitter wheel licenses, and the matching OpenSSL and compression library notices. The [PyInstaller bootloader exception](https://pyinstaller.org/en/stable/license.html) leaves dependency obligations in place. |
| Microsoft components | The GNU loader must match [Microsoft.Web.WebView2 1.0.3800.47](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3800.47). The Evergreen runtime is separate. Windows 10 and 11 provide the [Universal CRT](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment). Reject bundled ucrtbase.dll and api-ms-win-* copies from application search paths. |
| Native tools | Include the applicable MinGW-w64 and [GCC runtime exception](https://www.gnu.org/licenses/gcc-exception-3.1.html) materials. Check toolchain changes and runtime linkage. The [NSIS compression module](https://nsis.sourceforge.io/License) is set to zlib. Review the installer plugins and their included terms on each bundler update. |

The [supplemental notice sources](release/README.md) identify versions and upstream locations. The notice covers third-party components only. No automated check grants legal permission.

## 4. Resolve before external distribution

- [ ] Confirm the publisher and choose Sentry's own distribution terms. For an open-source release, select and add a project license with the owner's approval. Keep third-party rights and exceptions intact.
- [ ] Confirm rights and recipient terms for the CPython-supplied VCRUNTIME140.dll and VCRUNTIME140_1.dll. Review the Microsoft Distributable Code section of the exact Windows Python LICENSE.txt and [Microsoft’s distribution terms](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files). The build checks the two DLLs against Python's copies. It cannot verify publisher authorization or user agreement. Resolve this before sharing builds externally.
- [ ] Pick a new release version and synchronize the desktop label, Python, npm, Cargo, Tauri and lockfiles. Rebuild and update [release notes](RELEASE_NOTES.md). Keep the installer identity stable for upgrades.
- [ ] Validate a real signed upgrade on clean Windows 10 and 11 x64 systems with and without WebView2. Check the installer language and version prompts, app-open handling, shortcuts, scanner startup, history migration, uninstall choices and cleanup. Test portable use in a fresh folder as a standard user.
- [ ] Sign and timestamp the intended release with the approved publisher identity. The current build uses `--no-sign`. Establish a signing workflow that verifies inner executables and the final installer, repeats package checks accounting for signatures and regenerates checksums **after** signing. Verify the final signatures and checksums independently.
- [ ] Obtain approval for the destination, visibility and publication. Supply the two final packages, their updated checksum list and release notes. Confirm the downloaded bytes match the approved artifacts. Never attach a development build or the entire dist folder.
