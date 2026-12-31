# Windows release checklist

The owner chose **an unsigned first beta for Sentry 0.2.0**. Use the verified installer and portable ZIP from `dist`. The beta remains private until the outstanding checks below are complete. This exception is limited to 0.2.0. Later versions require signed compatibility evidence unless the release policy changes.

**Hold external binary distribution, including free previews.** See the [Microsoft runtime review](release/MICROSOFT-RUNTIME.md) for the verified files, open licensing questions and draft support inquiry.

**Security hold for the current packages.** The 0.2.0 builds identified in [the release notes](RELEASE_NOTES.md) bundle SQLite 3.50.2 through `rusqlite` 0.37.0 and `libsqlite3-sys` 0.35.0. [RUSTSEC-2026-0459](https://rustsec.org/advisories/RUSTSEC-2026-0459.html) describes a local memory disclosure involving a database and its write-ahead log. Sentry uses an unnamed temporary database for scan details and a fixed application data path for history. The scanner does not open repository files as SQLite databases. The advisory matters if a less trusted party can supply or replace the history database and its log.

Upgrade the bundled library before distribution. [rusqlite 0.41.0](https://docs.rs/crate/rusqlite/0.41.0) uses the patched `libsqlite3-sys` 0.39 series. Check the selected versions against current advisories, review the changed Cargo inventory and notices, rebuild both packages and confirm the SQLite version in the new executable. Repeat history, export, installer and clean Windows tests with the new hashes. Preserve results for the previous candidate separately.

## Licensing strategy

The owner chose the [MIT License](LICENSE) for Sentry's original code and documentation, copyright (c) 2026 felraine-dev. Preserve the copyright and permission notice with copies or substantial portions of Sentry, including commercial distributions. The [OSI text](https://opensource.org/license/mit) describes the grant and warranty disclaimer. Private hosting controls access to this repository. Recipients of MIT-licensed code may exercise the rights in that license.

Ship the root LICENSE as **LICENSE.txt** alongside the application. Keep dependency licenses, notices and source obligations separate. Sentry's MIT license does not relicense code, native libraries, fonts or icons supplied by others. Confirm rights to new contributions and imported assets before including them. Keep npm private and Cargo publishing disabled. The verified desktop bundles are the distribution candidates.

## Release versioning

Sentry uses numeric `MAJOR.MINOR.PATCH` versions following [Semantic Versioning](https://semver.org/spec/v2.0.0.html). During initial development, the project uses these conventions.

| Change | Next version from 0.2.0 |
| --- | --- |
| Compatible fixes, including packaging corrections | 0.2.1 |
| Features or a compatibility change during the preview, with migration notes where needed | 0.3.0 |
| First stable public interface for the scanner, CLI and reports | 1.0.0 |

Phase 4 adds reporting, scan profiles and runtime changes, so this preview advances the minor version. The development phase does not determine the version number. The JSON report schema has its own version, currently `1.1`. Keep `dev.sentry.inspector`, the Windows product name and the per-user installer identity stable across upgrades.

For each release, set the version in `pyproject.toml`, `src/sentry_inspector/__init__.py`, `desktop/package.json`, `desktop/src-tauri/Cargo.toml` and `desktop/src-tauri/tauri.conf.json`. Synchronize both npm root versions and the Sentry entry in Cargo.lock. The sidebar reads package.json. The scanner executable resources use pyproject.toml. Update README and the release notes. Check the lockfile diff before updating the review inventory.

Run `.\.venv\Scripts\python.exe -I -B tools\verify_release.py --metadata-only` before building. The full verifier also checks the numeric and displayed Windows versions, copyright, license file, and package contents. Windows uses a fourth numeric component of zero. Keep the preview label in the release notes. Reserve `vMAJOR.MINOR.PATCH` tags for approved releases and never replace an already released artifact with different bytes under the same version.

## 1. Prepare a trusted build

Use a clean Sentry checkout on Windows x64. Run the build as a standard user from the repository root, outside any untrusted folder. Start with the [Python setup](guides/scanner.md#run-from-powershell), the [Windows scanner prerequisites](guides/development.md#build-and-validate-the-windows-x64-sidecar) and the [desktop toolchain](guides/development.md#build-from-this-trusted-checkout). Use PowerShell 7.4 or later, Node 24, 7-Zip and Rust with its standard library copyright documentation installed.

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

### Security and regression review

Run the offline checks from the trusted checkout. Review skipped tests individually. Include the Windows filesystem cases for junctions, hard links and file replacement. Confirm that analysis keeps fixtures unchanged, reports escape untrusted text and secrets stay out of exports and advisory requests. Use the synthetic suites for comparison across versions. They cannot establish detection rates on unfamiliar projects.

~~~powershell
.\.venv\Scripts\python.exe -I -B -m pytest -q -rs
.\.venv\Scripts\python.exe -I -B tests\measure.py --extended --repeat 3
.\.venv\Scripts\python.exe -I -B tools\validate_large.py large --fill-folders
npm --prefix desktop test
.\desktop\node_modules\.bin\tsc.cmd --noEmit -p .\desktop\tsconfig.json
~~~

The preflight checks the local WebView entry point, [Content Security Policy](https://v2.tauri.app/security/csp/), global API setting and [Tauri capabilities](https://v2.tauri.app/security/capabilities/). Review changes to these settings, Windows overrides and the commands registered in `desktop/src-tauri/src/main.rs`. The configuration checks cover the source settings. Review the native handlers and their input validation separately.

### Package and desktop checks

Run against the unsigned artifacts. The installer check uses 7-Zip for inspection. It never installs the production executable. If 7z.exe is outside PATH, pass `--seven-zip` to the verifier and `-SevenZip` to the lifecycle test with the absolute path to the trusted tool.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\verify_release.py
cargo test --locked --manifest-path desktop\src-tauri\Cargo.toml -- --include-ignored
.\tools\test_desktop.ps1 -CrashRecovery
.\tools\test_desktop.ps1 -Installer
.\tools\test_installer.ps1 -Desktop
~~~

Use an interactive standard-user Windows session. Before opening either archive the desktop test compares its checksum with the local build manifest. Before launch it compares the extracted executables, loader, supporting files and scanner runtime with their build inputs. A mismatch requires investigation. Use `-Scale` on the portable test to exercise 100,000 local files, paging and search.

Add `-Phase3` to the last command when the archived, pinned Phase 3 setup file is available. The [lifecycle suite](guides/development.md#windows-installer-lifecycle) uses a disposable identity and tests the 0.1.0 baseline against the actual current setup version. A clean-system run with the production identity remains necessary.

The verifier checks the version labels, rebuilds notices from reviewed inputs, compares both SHA-256 values and verifies the complete application file list and contents in both packages. It checks the NSIS plugin DLLs against the local bundler and accounts for Tauri's bundle marker in Sentry.exe. Checksums detect changes relative to local inputs. Review the origin and integrity of those inputs separately.

Use [the offline archive comparison](release/MICROSOFT-RUNTIME.md#reproduce-the-checks) to verify the Python native files, WebView2 loader and notices against upstream packages. Check the Visual C++ signatures on Windows. Repeat this review when updating the runtime or delivery method.

Only the two Windows desktop packages are candidates. Keep the CLI, individual DLLs, development and staging folders, source trees under build, logs, scans and benchmarks out of the release. The standalone CLI lacks its own accompanying notice bundle.

For the first beta, leave `--no-sign` in the desktop build and use the original `dist\SHA256SUMS.txt`. Independently recompute both package hashes before upload and compare them after download. Display both SHA-256 values in the approved release notes and identify the build as unsigned. A checksum next to a download cannot establish the publisher's identity. Keep Windows protections enabled and record any blocks.

### Test Windows compatibility

The verifier inspects the [PE machine types](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format) and regular and delayed DLL imports. The NSIS launcher is x86. The application, scanner and native libraries are x64. Review new DLLs or [Windows API sets](https://learn.microsoft.com/en-us/windows/win32/apiindex/windows-apisets) before changing the allowlist. This static check cannot demonstrate that a particular OS exports every required function or that a dynamically loaded module will work.

Prepare a private [Windows compatibility kit](release/WINDOWS-TESTING.md) from the verified build. The commands below assume 7-Zip is on PATH. Both accept `--seven-zip` with a trusted executable path.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\prepare_compatibility.py
.\.venv\Scripts\python.exe -I -B tools\prepare_compatibility.py --check-results
~~~

Use these commands as written for the unsigned first beta. For a later signed candidate add `--signed` to both commands and retain the matching signing record. Use the same checkout and inputs throughout. Keep the independently recorded runner and manifest hashes. Copy back only the guest `result-*.json` records to the corresponding folder under `build\compatibility`. Retain the image and interactive test notes privately. Test results are local records with an operator-declared environment. Review their origin and details independently.

For the first beta, the second command checks the unsigned disclosure and both hashes in the release notes. It checks for bundled SQLite 3.54.0 or later in the verified notices and reports Windows coverage independently. It requires a passing installed and portable report on each OS for the exact candidate. Development reports do not count. Missing, failed, malformed or mismatched evidence blocks the check, as does an unsigned version other than 0.2.0. The check compares signature mode, manifest, package hashes, version, OS build and WebView2 registration. A passing summary still requires review of the [interactive matrix](release/WINDOWS-TESTING.md#interactive-release-matrix). Keep failures for investigation. Repeat the tests after changing any release artifact.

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

- [x] Apply MIT to Sentry's own code, credit felraine-dev and include the full license in the EXE and ZIP distributions.
- [x] Advance the private preview to 0.2.0, synchronize manifests and lockfiles, and verify the Windows and CLI versions.
- [x] Compare the 0.2.0 runtime and notices with the Python.org and WebView2 packages. Review the Windows license conditions and record [the evidence](release/MICROSOFT-RUNTIME.md).
- [ ] Confirm the publisher's right to distribute the two Python-supplied Visual C++ DLLs and Microsoft code linked into the Windows Python binaries. Record the applicable terms and scope.
- [ ] Confirm and test how distributors and external users agree to any required Microsoft protections for both the installer and direct ZIP downloads.
- [ ] Confirm the publisher and review [release notes](RELEASE_NOTES.md), license scope and distribution rights for the exact public candidate.
- [x] Check the private 0.2.0 packages on the Windows 11 development host, including portable recovery, isolated upgrade, repair, uninstall and the PowerShell 5.1 portable smoke test.
- [x] Run the [security and regression review](#security-and-regression-review) on the private 0.2.0 candidate. The host covered NTFS junctions and hard links. The real file symlink case requires a user or test image permitted to create symbolic links.
- [ ] Replace the affected bundled SQLite, recheck advisories, review updated notices and test the rebuilt packages. Run the file symlink case on a suitable Windows test image.
- [x] Record the owner's choice to ship 0.2.0 as an unsigned first beta. No certificate, signing service or timestamp is required for this beta.
- [ ] Collect and independently review all four unsigned portable and installed smoke results on clean Windows 10 22H2 x64 and Windows 11 x64 images.
- [ ] Validate a real upgrade with the exact beta on clean Windows 10 and 11 x64 systems. Check WebView2 presence and missing-runtime handling where available, language and version prompts, app-open handling, shortcuts, startup, history migration, uninstall choices and cleanup. Test portable use in a fresh folder as a standard user.
- [ ] Confirm the unsigned warning, checksum instructions and both independently verified hashes in the final release notes. Record and resolve any Windows security blocks.
- [ ] Obtain approval for the destination, visibility and publication. Supply the two final packages, their updated checksum list and release notes. Confirm the downloaded bytes match the approved artifacts. Never attach a development build or the entire dist folder.

## 5. Future signed releases

The [Windows signing guide](release/WINDOWS-SIGNING.md) and isolated packaging rehearsal remain available. Before a signed release, confirm the publisher certificate, key provider and timestamp service. Run the preflight, sign and timestamp the approved candidate, and independently verify the installer, installed and portable applications, scanner, uninstaller and final checksums. Test only that signed candidate for its release. Never combine signed and unsigned test evidence.
