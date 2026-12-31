# Building and testing Sentry

[About Sentry](../README.md) · [Scanner setup](scanner.md#run-from-powershell) · [Windows desktop](desktop.md) · [Release checklist](../RELEASING.md)

## How Sentry works

The Windows app and the command-line interface share a scanner. Both inspect repository contents as untrusted data. The desktop adds scan controls, a findings viewer, local history and report export.

| Component | Responsibility |
| --- | --- |
| [Python scanner](../src/sentry_inspector/) | Walk local folders or validate GitHub snapshots, classify files, run static checks and assemble reports. |
| [Command-line interface](../sentry.py) | Run the scanner from a trusted checkout and print text or JSON. |
| [Rust desktop bridge](../desktop/src-tauri/src/) | Start and stop the packaged scanner, handle progress, store report rows and write exports. |
| [React and TypeScript interface](../desktop/src/) | Configure inspections, display evidence as text and let the user select dependency versions for optional lookups. |
| [Packaging and validation tools](../tools/) | Build and compare the Windows packages against their expected contents. |

Run commands in a trusted Sentry checkout, outside any repository being inspected. Start with the [Python environment](scanner.md#run-from-powershell). To work on the scanner alone, run the [scanner tests](#test-and-measure). To build the Windows application, prepare the scanner sidecar first.

## Build and validate the Windows x64 sidecar

Use the trusted checkout and virtual environment from the scanner setup. The following commands build both unsigned layouts and check them against the source CLI.

~~~powershell
.\.venv\Scripts\python.exe -I -m pip install --only-binary=:all: "pyinstaller==6.22.3"
.\.venv\Scripts\python.exe -I -B tools\build_sidecar.py
.\.venv\Scripts\python.exe -I -B tools\validate_sidecar.py
~~~

The desktop uses the [PyInstaller folder layout](https://pyinstaller.org/en/stable/operating-mode.html) in `dist\sentry-engine`. The executable loads its libraries from the adjacent `sentry-runtime` folder, avoiding per-scan extraction. Each scan still gets a fresh process and a private temporary directory. The standalone CLI at `dist\sentry-engine-x86_64-pc-windows-msvc.exe` remains a single executable that unpacks at startup.

The validation harness stages each layout separately, restricts PATH, checks all parser grammars, compares JSON excluding elapsed time and tests exit codes 0, 1 and 2. The internal parser child launches the same executable with one fixed worker switch and exchanges data via pipes.

The standalone CLI also supports the [GitHub command](scanner.md#inspect-a-public-github-repository). Only test a live download with a public repository you have permission to inspect.

## Build from this trusted checkout

Use PowerShell 7.4+, Node.js 24, Rust stable for Windows x64 and a matching native C/C++ toolchain. The standard Windows setup uses Visual Studio C++ Build Tools with the Windows SDK. Build and validate the Python sidecar above first. Use a trusted toolchain and the checked-in lockfiles.

The reviewed preview uses the Windows GNU toolchain. See the [build inventory and prerequisites](../RELEASING.md#1-prepare-a-trusted-build) for exact versions. For a different development environment, use `-Development` to label unreviewed inputs for local testing. Keep the Rust standard library license documentation installed.

~~~powershell
npm --prefix desktop ci
.\tools\build_desktop.ps1 -Installer
~~~

The script runs frontend and native tests, builds the embedded Tauri interface, verifies the copied engine and runtime hashes and writes `dist\Sentry-windows-x64.zip`. With `-Installer` it also uses Tauri's NSIS bundler to produce `dist\Sentry-Setup-x64.exe`. The first installer build may download the packaging tools. There is no separate web server. On a GNU toolchain, use a resource compiler that handles spaces in paths and a linker that preserves Tauri's Common Controls v6 manifest. Tauri stages the desktop engine with a [target-specific filename](https://v2.tauri.app/develop/sidecar/) and bundles its [runtime directory](https://v2.tauri.app/develop/resources/) with the nested grammar modules intact.

The native bridge exposes no shell command or general file access. The scanner job has a 1.5 GiB combined memory limit. Inventory and skipped entries travel individually with a 32 KiB row cap. The remaining summary has a 32 MiB limit. A large ZIP still needs memory for metadata. Scans can fail if memory or disk runs out. Analysis time limits remain cooperative. Runtime redistribution rights and validation on clean Windows 10 and 11 machines remain open.

## Test and measure

~~~powershell
.\.venv\Scripts\python.exe -I -m pytest -q -rs
.\.venv\Scripts\python.exe -I tests\measure.py
.\.venv\Scripts\python.exe -I -B tests\measure.py --extended --repeat 5
~~~

Only run these development commands from a trusted Sentry checkout. Tests generate disposable fixtures, including hard links and junctions. No target project is imported. The OSV tests use synthetic responses and do not contact the service.

The security suite checks local folders and in-memory snapshots. It exercises private values in file extensions, partial results, parser launch restrictions and offline operation. The process and socket guards observe the parent scanner. They do not sandbox the child. Native tests cover inventory storage and export. Frontend tests verify that suspicious names, evidence and references stay visible as inert text.

The default measurement retains the 16-file smoke set. The extended set has 32 files labelled for review and 32 negative controls, spanning all current offline text rules. Binary indicators and online advisory matches have separate tests. A file with one or more signals counts once. Precision is TP / (TP + FP) and recall is TP / (TP + FN). An undefined ratio is null. The separate `rule_pairs` result lists missed and unexpected (file, rule) pairs, so a different rule firing on the same file remains visible. Partial coverage, missing files and inconsistent repeat scores fail the run.

The script records peak Python allocations in a separate tracing pass. Timed runs use the same generated files with a fresh parser worker per scan. The median includes worker startup. Tracing excludes native memory and other processes. The labels describe patterns for review. They are hand-selected with knowledge of the rules and cannot estimate real-world malware detection rates.

### Windows release benchmark

Build the desktop release from this trusted checkout first. The opt-in test launches the local `dist\Sentry-release\Sentry.exe` in scan-host mode with its packaged engine. Run it separately from other tests and heavy disk activity.

~~~powershell
cargo test --locked --manifest-path desktop\src-tauri\Cargo.toml --release --features packaged-benchmark engine::benchmark::packaged_scans -- --ignored --nocapture
~~~

Each `SENTRY_BENCH` line contains JSON with five samples. The workloads are one small file, 500 short scripts across five languages, 16 MiB of long lines and 10,000 small files. Every Standard scan must complete with the expected byte, file and finding totals and zero skips. The test closes its scan folder and checks for remaining job processes. A 90-second watchdog bounds each scan.

- **median_elapsed_ms** covers the scan host, packaged runtime, scanner, native inventory collection and scan-folder cleanup. Fixture creation, UI rendering and export are outside this timer.
- **median_analysis_ms** is the engine's own duration inside that interval. The two medians cannot isolate a single source of overhead.
- **max_job_bytes** is the largest Windows job peak commit across the five runs. It includes the packaged scanner and parser when used. It excludes the parent test, its SQLite storage and the WebView. Commit and physical RAM usage differ.
- **median_export_ms** covers writing the complete JSON report to a buffered temporary file and flushing the buffer. It excludes the save dialog, publication to a destination and durable disk sync.

Compare the same workload, build type and machine across revisions. All runs use synthetic files with warm filesystem caches possible. Use the separate ZIP64 checks below for the Deep and Large profile boundaries.

## Desktop integration tests

From an interactive Windows session, run `.\tools\test_desktop.ps1` after building the portable ZIP. This offline test extracts a fresh copy, drives the native controls, cancels an inspection while a syntax worker is running, verifies cleanup and rescans synthetic fixtures. It also exercises the native save dialog and checks that text and JSON preserve partial coverage, exclude a synthetic credential and reflect the original scan when files change. It needs Windows accessibility support and a usable WebView2 runtime.

The suite puts the disposable Sentry window in the background before closing it. Windows may select a helper window when the order changes, so the test verifies the app window and its process before requesting a normal close. A passing test requires exit code zero within four seconds and no remaining scan helpers or scan directory. Forced cleanup counts as a test failure.

Add `-CrashRecovery` to simulate two abrupt exits during synthetic scans. The test interrupts only the disposable app copies, then verifies recovery on restart, junction isolation, preservation of unmarked files and normal shutdown. It works with both the portable ZIP and the extracted installer.

Run `.\tools\test_desktop.ps1 -Installer` with 7-Zip on PATH or provide the absolute path to 7z.exe using `-SevenZip`. It checks the extracted files against the release build and runs the same desktop scenarios. This test leaves installed applications and shortcuts alone. Test installation, upgrade and uninstallation on clean Windows machines before distribution.

The desktop tests also exercise a one-file cutoff and an adjusted rescan. To add a live scan, pass `-GitHubSample` followed by an authorized public owner/repository name. This contacts GitHub. The default suite stays offline.

For an authorized folder-heavy sample, add `-GitHubProfile 'Large repository' -MinimumGitHubEntries 750001` to verify the desktop scans beyond the previous combined limit. The test checks the selected profile, inventory counts, early stops and temporary directory cleanup. Download size, timing and repository contents may change.

For a repository expected to contain only supported text files, add `-RequireCompleteText` to the live test. It fails on any skip, partial status or mismatch between inventoried and analyzed files. The offline desktop test also checks for a Unicode control after 70,000 characters and verifies that the file receives full coverage.

Add `-Scale` to exercise Deep with 100,000 disposable local text files instead of 201. The synthetic ZIP64 checks below generate small four-byte files. Add `--fill-folders` to fill the combined budget with explicit folders as well. This tests count boundaries and storage. Real projects can take longer to inspect.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\validate_large.py deep
.\.venv\Scripts\python.exe -I -B tools\validate_large.py large
.\.venv\Scripts\python.exe -I -B tools\validate_large.py large --fill-folders
cargo test --locked --manifest-path desktop\src-tauri\Cargo.toml -- --include-ignored
~~~

## Windows installer lifecycle

After building the installer from this trusted checkout, use **64-bit PowerShell 7.4 or later without administrator privileges**. Keep the generated Tauri NSIS scripts and compiler in the build tree. Use 7-Zip on PATH or supply `-SevenZip` with its full executable path.

~~~powershell
.\tools\test_installer.ps1
.\tools\test_installer.ps1 -Phase3 -Desktop
~~~

The first command uses the current package for both test versions. The second requires the archived `dist\phase-3\Sentry-Setup-x64.exe` matching the pinned checksum. It tests the change from a single-file scanner to the separate runtime directory. `-Desktop` runs the offline desktop suite against the upgraded installation and requires an interactive session with WebView2.

The test verifies the local setup checksum and builds two temporary installers from the generated NSIS scripts. The first uses the `0.1.0` baseline and the second uses the version embedded in the current setup. They register a real per-user Windows app temporarily under a unique test identity. The test redirects install locations, shortcuts and profile markers under `build` and disables WebView2 downloads. It checks installed file hashes, shortcut targets, a local scan, upgrade, reinstall of a missing grammar, a custom Unicode path and removal with and without test data. It also checks that unrelated files survive. The run removes its temporary registration and files on exit.

Before distribution, test the [exact beta packages](../release/WINDOWS-TESTING.md) on clean Windows 10 and 11 systems. Cover the interactive setup and upgrade choices, launch from the Start menu, missing WebView2, upgrade with the app open, actual scan history and both uninstall choices from Windows Settings. Use disposable accounts for data removal.
