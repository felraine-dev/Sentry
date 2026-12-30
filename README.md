# Sentry

**Inspect before you execute.**

Sentry is a local-first repository inspector for developers deciding what to review before an install. Inspect a local directory offline or explicitly request a public GitHub snapshot. Analysis runs on your machine without executing repository code. A report with zero findings does not establish safety.

The first Windows beta, **0.2.0**, is unsigned and remains private. See the [release notes](RELEASE_NOTES.md) for checksum verification, installation and known limitations. Maintainers can follow the [release and redistribution checklist](RELEASING.md).

## License

Sentry's original code and documentation are available under the [MIT License](LICENSE). Copyright (c) 2026 felraine-dev. Keep the copyright and permission notice with copies or substantial portions of Sentry. Commercial use, modification and redistribution are permitted under those terms.

Third-party components retain their own licenses. See the [notice sources](release/README.md) and the license files in each Windows package. Repository access stays private until the owner chooses to publish.

## Run from PowerShell

Use the trusted project directory, outside the target. Choose a stationary, local, ordinary directory that you are authorized to inspect. Never activate a target's virtual environment. Do not point the CLI at a network share, a live adversarial tree or an archive. The isolated launcher requires Python 3.13 or later. This installation already contains a test environment.

~~~powershell
Set-Location -LiteralPath 'F:\Coding Projects\Sentry'
.\.venv\Scripts\python.exe -I sentry.py rules list
.\.venv\Scripts\python.exe -I sentry.py scan .\src
.\.venv\Scripts\python.exe -I sentry.py scan .\src --format json
.\.venv\Scripts\python.exe -I sentry.py scan --help
~~~

Replace .\src with a quoted absolute directory path to inspect a different local snapshot. Use only plain paths, never paste commands from a target README. To save JSON to a private location outside the target, pipe it to Set-Content -Encoding utf8 with a trusted, new output filename. Reports contain filenames and can be sensitive.

On a fresh trusted clone, use a trusted Python installation and create the environment once.

~~~powershell
py -3.14 -I -m venv .venv
.\.venv\Scripts\python.exe -I -m pip install --only-binary=:all: "packaging>=26,<27" "pytest>=8.4,<10" tree-sitter==0.27.0 tree-sitter-python==0.25.0 tree-sitter-javascript==0.25.0 tree-sitter-typescript==0.23.2 tree-sitter-bash==0.25.1 tree-sitter-powershell==0.26.4
~~~

## Scan profiles

Choose **Standard**, **Deep**, or **Large repository** on New scan or in Settings. Start with Deep for a project near 100,000 files. Choose Large repository when there are more files, many directories or a larger download. Selecting a profile restores its numeric limits and keeps your history and exclusion choices. You can adjust individual values in **Scan limits**.

| Budget | Standard | Deep | Large repository |
|---|---:|---:|---:|
| Regular files | 20,000 | 100,000 | 500,000 |
| Combined files and folders | 30,000 | 150,000 | 1,050,000 |
| Analysis time | 60 s | 600 s | 1,800 s |
| Per file | 1 MiB | 4 MiB | 8 MiB |
| Total bytes read | 64 MiB | 512 MiB | 1,536 MiB |
| GitHub download | 32 MiB | 256 MiB | 1 GiB |
| Download time | 60 s | 300 s | 900 s |
| Expanded archive | 64 MiB | 512 MiB | 1,536 MiB |
| ZIP index | 8 MiB | 32 MiB | 160 MiB |

Each budget applies independently. For example, a repository with 500,000 files and 550,000 folders fits both count limits on Large repository. A single additional folder would exceed the combined limit. The desktop shows the combined limit under the profile buttons and adjusts it when a custom file count needs more room. GitHub scans check the entire ZIP index, including parent folders and files that will be skipped. The index size depends on path lengths and ZIP metadata.

A repository under both count limits can still exceed the byte, time or finding limits. All profiles retain the default 200-fold compression ratio ceiling, 32 levels of nesting, 2,000 findings and 10,000 dependency entries.

Use --profile standard, --profile deep or --profile large with either CLI command. Explicit numeric flags override individual preset values. Without a named profile the CLI uses Standard limits and shares the analysis timer with the download unless you supply --max-download-seconds.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py scan .\src --profile deep --format json
.\.venv\Scripts\python.exe -I sentry.py scan .\src --profile large --progress
~~~

**Exclude build and dependency folders** is off by default. The CLI equivalent is --exclude-generated. It skips directories named node_modules, .venv, __pycache__, dist, build, target or vendor, ignoring case. Each skipped subtree is recorded once. These folders can contain important findings. Exclusions never reduce GitHub download sizes or bypass archive safety checks.

## Inspect a public GitHub repository

Use the dedicated github command with a public HTTPS repository URL. The ordinary scan command only accepts local paths.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py github https://github.com/octocat/Hello-World
.\.venv\Scripts\python.exe -I sentry.py github https://github.com/octocat/Hello-World --format json
.\.venv\Scripts\python.exe -I sentry.py github --help
~~~

Only the default branch is supported. No authentication, private repositories, branch links, arbitrary download URLs, cookies, Git, hooks, checkouts or submodule initialization. The request discloses the owner, repository name and normal connection metadata to GitHub. Sentry contacts api.github.com directly and accepts only the expected same-repository HTTPS redirect to codeload.github.com. DNS answers must be public. Direct connections may fail behind mandatory proxies. Rate limits and unavailable repositories return exit 2. OSV remains a separate opt-in.

Sentry reads the [GitHub ZIP snapshot](https://docs.github.com/en/rest/repos/contents#download-a-repository-archive-zip) through a temporary file in a fresh temporary directory. It validates the index before invoking analysis. Member paths are virtual and never written to disk. Temporary storage is released on return, error or handled interruption. Abrupt termination or power loss may prevent cleanup.

| Limit | Default |
|---|---:|
| --max-download-bytes | 33,554,432 (32 MiB) |
| --max-extracted-bytes | 67,108,864 (64 MiB across entries) |
| --max-zip-ratio | 200 per member |
| --max-file-bytes | 1,048,576 (1 MiB) |
| --max-seconds | 60 shared by fetch, validation and analysis unless a separate download budget is set |
| --max-download-seconds | Optional. When supplied, --max-seconds covers archive validation and analysis |

The ZIP must use stored or DEFLATE entries and one wrapper directory. Sentry accepts single-volume ZIP64 with a fixed-size end record and contiguous locator. Split volumes, encryption, unsafe paths, aliases, links, special files and violations of archive limits reject the snapshot. The hard ceilings are 1,050,000 entries plus the wrapper directory, a 160 MiB index and 128 levels of nesting. Sentry validates the entire bounded index before inspecting file contents. Oversized files still count toward expansion limits. They are listed and skipped without decompressing them. Nested archives stay opaque.

If the file count limit is reached, the report retains earlier findings and shows partial coverage. After archive validation, coverage.snapshot_files gives the total number of regular files, while coverage.files_found counts those inventoried. Local scans may stop before the total is known. The Skipped list records the stop point once. It cannot enumerate every file beyond that point.

Use --progress for JSON events on stderr. GitHub events distinguish contacting the API, waiting for the snapshot, receiving bytes and validating the archive. The total is null if GitHub omits the length. Source metadata includes download_ms. Coverage duration includes the download and excludes optional OSV requests. CLI deadlines are cooperative and blocking system calls can overrun them.

The JSON source object contains the repository, HEAD reference, download byte count and archive SHA-256. HEAD can move. The digest identifies the downloaded bytes and is not a signature or a Git commit ID. If parsing JSON in PowerShell 7, use ConvertFrom-Json -AsHashtable to preserve the empty extension key for extensionless files.

## Read a report

- Exit 0 indicates completed traversal. Exit 1 indicates partial coverage. Exit 2 indicates invalid input or a fatal root error. Findings do not set the exit code. Invalid CLI syntax goes to argparse's stderr.
- Read coverage and skipped entries first. Counts include observed regular files even if their content was skipped. Directory counts exclude the root. A skipped directory represents an uncounted subtree. Early stops omit unknown entries. Text coverage requires completion of the applicable checks. A partial file can still generate findings.
- JSON includes file paths, roles, extensions, language hints, sizes, findings, limits, skips and coverage. Language hints use suffixes. Each finding includes severity, confidence, redacted evidence, an explanation, possible impact and a review action. A null line identifies file-level or parsed manifest evidence.
- Partial coverage is expected in many repositories. Sentry skips .git directories, links, archives, binary files, invalid UTF-8 and oversized files. No .gitignore exclusions. JSON with duplicate keys is considered invalid. Relative paths over 1,024 characters are skipped.
- Credential and bidirectional Unicode checks cover long lines in 16,384-character steps. The scanner checks its deadline between steps and looks ahead up to 260 characters so a token can cross a boundary. Each of these rules reports its first match per physical line.
- Agent instruction and Markdown comment checks still read at most 16,384 characters per line. The lifecycle script parser skips decoded commands longer than 16,384 characters. Sentry reports partial coverage when these limits apply.
- The CLI spools inventory and skipped rows to temporary storage as needed. The extension summary groups new suffixes after 10,000 distinct extensions under [other]. The inventory keeps each file's extension. Use scan --help for overrides. Raising limits increases memory, disk and time exposure. The deadline is cooperative.

## Agent instructions and settings

Sentry recognizes AGENTS.md and its override, Claude instructions and settings, Cursor rules, Copilot instructions and prompts, SKILL.md, Gemini guidance, Codex project settings and common MCP JSON files. The inventory field agent_kind distinguishes instructions, claude-settings, codex-settings and mcp. Detection is deterministic and offline. No target-supplied instruction, environment reference, command, host or link is followed.

| Rules | Review focus |
|---|---|
| AI001–AI005 | Requests to transfer secrets, override safeguards, send project data externally, delete important data or expose credentials |
| AI006–AI008 | Permissive settings, configured command hooks and non-loopback HTTP hooks |
| MCP001–MCP002 | Package runners, inline interpreters and other local server commands |
| MCP003–MCP004 | Non-loopback endpoints and possible literal credentials in environment or header fields |

Instruction checks use short English action-and-target patterns, simple negation, a one-line lookahead and limited Unicode folding. They also examine HTML comments in Markdown and selected Claude prompt hooks. Read each result in context. Examples and cautions can still trigger a match, and indirect, encoded or multilingual requests can be missed.

Structured checks inspect selected fields in strict JSON or TOML up to 131,072 characters. They report a signal once per rule per file without disclosing server names, commands, URLs or field values. File-level findings have no guessed line numbers. The checks do not establish that a client trusts the configuration or would launch a server. Explicit loopback IPs and localhost are treated as local without DNS. Client-specific extensions such as JSON with comments are outside the supported grammar.

## Local filesystem boundaries

The scanner opens the root one component at a time and keeps a directory handle throughout traversal. Windows uses handle-based enumeration and relative opens with reparse protection. POSIX uses directory descriptors and no-follow opens. The Windows backend is tested on local NTFS. Other filesystems may return partial coverage or fail to open.

On supported Windows 11 systems, Sentry can query [file metadata](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-file_stat_basic_information) relative to the open parent directory. This avoids two additional opens for each ordinary file. The scanner still checks the volume, file identity, link count, size and modification time before accepting data, including a fresh check of the name after reading. Windows 10 and systems without a usable query result retain the checked handle path. Links and offline files remain excluded.

Reparse points, symbolic links, hard-linked files, repeated directories, device changes and detected offline placeholders are skipped. File identity, size, modification time and link count are checked around reads. Reads are charged to the byte budget even if discarded due to a detected change. If the tree changes, review skipped paths and repeat the scan on a stationary copy.

This is not an atomic snapshot. Same-volume mounts, concurrent changes that preserve file metadata, filesystem drivers and blocking OS calls remain limitations. Avoid network folders, cloud placeholders, live adversarial trees and scanning from inside the target. Local archive files are skipped.

## Language-aware inspection

The CLI uses pinned Tree-sitter grammars for Python, JavaScript/JSX, TypeScript/TSX, Bash and PowerShell. Re-run the trusted installation command above when upgrading an older environment. Common extensionless scripts are recognized by their first interpreter line. Sentry never invokes that interpreter. Decoded npm lifecycle commands are inspected as Bash fragments, which may differ from the actual shell on Windows.

| Signal | Review focus |
|---|---|
| RUN001–RUN003 | Adjacent download and interpreter pipeline stages, evaluation calls, hidden PowerShell processes |
| RUN004 | Nonconstant shell commands in Python or Node.js |
| RUN005–RUN006 | Evaluation of directly nested decoded data or network responses |
| JS001, PY001, PS001 | JavaScript Function construction, Python pickle loading, explicit PowerShell execution policy bypass |
| ENC001–ENC002 | Encoded PowerShell command arguments and long encoded literals supplied to selected decoders |
| FS001–FS002 | Recursive removal targeting literal filesystem roots |

Syntax findings use source sentry.tree-sitter and one-based inclusive line ranges. Hook evidence names the script instead of guessing a manifest line. Comments and quoted examples alone do not trigger call rules. Credential and Unicode checks still inspect raw text. The analyzer recognizes selected aliases and direct call shapes. It does not prove reachability, resolve every shadowed name, trace variables across files or execute dynamic content. Review matches in context.

The scanner starts one trusted Python parser worker on demand per scan. Only the grammar choice and source text travel to the worker over local pipes. It has the same OS permissions as the scanner. A separate process helps contain parser crashes but provides no OS security sandbox. Syntax input is limited to 256 KiB, 60,000 tree nodes and 2,048 matches per request. An exchange has up to three seconds within the remaining scan deadline. After three worker failures further requests are skipped. Parser errors and limits produce partial coverage, and available text findings are retained.

## Test and measure

~~~powershell
.\.venv\Scripts\python.exe -I -m pytest -q -rs
.\.venv\Scripts\python.exe -I tests\measure.py
.\.venv\Scripts\python.exe -I -B tests\measure.py --extended --repeat 5
~~~

Only run these development commands from a trusted Sentry checkout. Tests generate disposable fixtures, including hard links and junctions. No target project is imported. The OSV tests use synthetic responses and do not contact the service.

The security suite checks local folders and in-memory snapshots. It exercises private values in file extensions, partial results, parser launch restrictions and offline operation. The process and socket guards observe the parent scanner. They do not sandbox the child. Native tests cover inventory storage and export. Frontend tests verify that suspicious names, evidence and references stay visible as inert text.

The default measurement retains the 16-file smoke set. The extended set has 32 files labelled for review and 32 negative controls, spanning all current offline text rules. Binary indicators and online advisory matches have separate tests. A file with one or more signals counts once. Precision is TP / (TP + FP) and recall is TP / (TP + FN). An undefined ratio is null. The separate rule_pairs result lists missed and unexpected (file, rule) pairs, so a different rule firing on the same file remains visible. Partial coverage, missing files and inconsistent repeat scores fail the run.

The script records peak Python allocations in a separate tracing pass. Timed runs use the same generated files with a fresh parser worker per scan. The median includes worker startup. Tracing excludes native memory and other processes. The labels describe patterns for review. They are hand-selected with knowledge of the rules and cannot estimate real-world malware detection rates.

### Windows release benchmark

Build the desktop release from this trusted checkout first. The opt-in test launches the local **dist\Sentry-release\Sentry.exe** in scan-host mode with its packaged engine. Run it separately from other tests and heavy disk activity.

~~~powershell
cargo test --locked --manifest-path desktop\src-tauri\Cargo.toml --release --features packaged-benchmark engine::benchmark::packaged_scans -- --ignored --nocapture
~~~

Each SENTRY_BENCH line contains JSON with five samples. The workloads are one small file, 500 short scripts across five languages, 16 MiB of long lines and 10,000 small files. Every Standard scan must complete with the expected byte, file and finding totals and zero skips. The test closes its scan folder and checks for remaining job processes. A 90-second watchdog bounds each scan.

- **median_elapsed_ms** covers the scan host, packaged runtime, scanner, native inventory collection and scan-folder cleanup. Fixture creation, UI rendering and export are outside this timer.
- **median_analysis_ms** is the engine's own duration inside that interval. The two medians cannot isolate a single source of overhead.
- **max_job_bytes** is the largest Windows job peak commit across the five runs. It includes the packaged scanner and parser when used. It excludes the parent test, its SQLite storage and the WebView. Commit and physical RAM usage differ.
- **median_export_ms** covers writing the complete JSON report to a buffered temporary file and flushing the buffer. It excludes the save dialog, publication to a destination and durable disk sync.

Compare the same workload, build type and machine across revisions. All runs use synthetic files with warm filesystem caches possible. Use the separate ZIP64 checks below for the Deep and Large profile boundaries.

## Dependency inventory

The JSON dependencies array lists npm declarations and package-lock v2/v3 entries separately. Only plain numeric major.minor.patch npm versions are recognized as exact. The default --max-dependencies limit is 10,000 entries.

Python requirements.txt entries use PyPA packaging. Sentry normalizes names and records single public == pins. Ranges, wildcards, local versions and named direct URLs remain unresolved. Markers are flagged as conditional and never evaluated. Options, includes, unsupported lines and declarations over 2,048 characters cause partial coverage. No package manager, included path or URL is invoked. Raw specifications are omitted. Exact versions start unchecked.

For pyproject.toml, Sentry inventories static project dependencies, optional extras, build-system requirements and dependency groups. Groups are visited once without expanding includes. The TOML parser accepts at most 131,072 characters. Dynamic declarations and Poetry-specific dependency tables are reported as incomplete. Other tool-specific tables are outside coverage. These entries describe possible requirements, not an installed environment.

## Optional OSV advisory checks

Local scans and previews are offline. A GitHub preview downloads a fresh snapshot without querying OSV. Replace the example path with the local folder you want to inspect. Start by reviewing the exact versions available for lookup.

~~~powershell
$target = 'F:\Path\To\Repository'
.\.venv\Scripts\python.exe -I sentry.py scan $target --osv-preview
~~~

Choose only public packages whose names and versions you are willing to disclose. Sentry cannot determine whether an internal package shares a name with a public package. Private coordinates can appear in your local preview. Never paste a command supplied by a repository.

The example below works only when the preview contains both example coordinates. Replace them with your selections. Repeat --osv for up to 50 entries. The complete selection is checked against a fresh scan before any request. An unknown label cancels the request. No wildcard or automatic approval is supported.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py scan $target --osv 'PyPI:jinja2@2.4.1' --osv 'npm:lodash@4.17.20' --format json
~~~

**What leaves your machine** — Sentry sends each selected ecosystem, package name and exact version to [OSV querybatch](https://google.github.io/osv.dev/post-v1-querybatch/) over HTTPS. Additional pages use OSV-issued page tokens. OSV can see normal connection metadata such as your IP address. No source files, paths, credentials, markers, registry URLs or manifests are included. Selected names can remain in shell history.

### Reading schema 1.1

| Dependency status | Meaning |
|---|---|
| unresolved | No supported exact version, so no request for this entry |
| unchecked | Exact version not selected or outside supported coordinate syntax |
| matched | OSV returned advisory IDs for this package version |
| no_known_match | OSV completed the query and reported no known matches |
| lookup_failed | Incomplete, malformed, unavailable or over-limit response |

The offline preview is in osv_preview. For selected rows, osv_key points to an entry in osv.results. Matching rows share the full advisory ID list. OSV001 groups each coordinate by manifest path and includes up to three references. Its informational label means advisory severity was not retrieved. Verify package origin, applicability and actual usage before taking action. A match does not prove installation or exploitability.

The online step follows the local scan and has its own cooperative 15-second budget, five-second socket timeout, three-page cap, 1 MiB response limit per page and 500 IDs per coordinate. Redirects are rejected. A failed lookup or truncated findings list causes partial status and exit 1 while preserving local results. Check osv.omitted_findings if the findings limit was reached. Invalid selections return exit 2. Local coverage.duration_ms excludes online time.

## Build and validate the Windows x64 sidecar

Use the trusted checkout and virtual environment prepared above. The following commands build both unsigned layouts and check them against the source CLI.

~~~powershell
.\.venv\Scripts\python.exe -I -m pip install --only-binary=:all: "pyinstaller==6.22.3"
.\.venv\Scripts\python.exe -I -B tools\build_sidecar.py
.\.venv\Scripts\python.exe -I -B tools\validate_sidecar.py
.\dist\sentry-engine-x86_64-pc-windows-msvc.exe github https://github.com/octocat/Hello-World
~~~

The desktop uses the [PyInstaller folder layout](https://pyinstaller.org/en/stable/operating-mode.html) in `dist\sentry-engine`. The executable loads its libraries from the adjacent `sentry-runtime` folder, avoiding per-scan extraction. Each scan still gets a fresh process and a private temporary directory. The standalone CLI at `dist\sentry-engine-x86_64-pc-windows-msvc.exe` remains a single executable that unpacks at startup.

The validation harness stages each layout separately, restricts PATH, checks all parser grammars, compares JSON excluding elapsed time and tests exit codes 0, 1 and 2. The internal parser child launches the same executable with one fixed worker switch and exchanges data via pipes.

## Windows desktop

Use **Sentry-Setup-x64.exe** for a per-user Windows installation. The desktop needs the Microsoft Edge WebView2 runtime. The installer can contact Microsoft if that runtime is missing. This private build is unsigned.

For an earlier 0.1.0 preview, uninstall the old application before installing this build to avoid mixing runtime files. Leave data removal unchecked to retain history. Both Windows packages include **LICENSE.txt**, **THIRD-PARTY-NOTICES.txt**, **Inter-LICENSE.txt** and **THIRD-PARTY-SOURCES.zip** beside Sentry.exe. Keep these files with the app.

Check the installed version in the desktop sidebar or Windows file properties. In a trusted installation folder, run `.\sentry-engine.exe --version`. From a trusted source checkout, use `.\.venv\Scripts\python.exe -I -B sentry.py --version`.

For portable use, extract the **entire** Sentry-windows-x64.zip into a fresh trusted folder separate from the repositories being inspected. Open Sentry.exe as a normal user. Keep sentry-engine.exe, the **sentry-runtime** folder and any loader DLL beside it. Replace the complete folder when updating. Mixing versions or moving the executable alone can break scanning.

Choose **Local folder** or enter a public repository under **GitHub URL**. Adjust the limits before starting. A partial scan means coverage or analysis was incomplete. Check the Skipped tab and any stop reason. The Dependencies tab offers an optional rescan for selected exact package versions. This contacts OSV and downloads the default branch again for GitHub scans. The snapshot may have changed.

The desktop reserves the full **Analysis time** for validation and inspection. A Windows monitor stops the GitHub scan job after 20 seconds without transfer progress during startup or download. Socket timeouts can end it sooner. The monitor disarms when validation starts. The download display uses actual byte counts and only estimates completion if GitHub provides a total. Once the archive has been indexed, the inventory can show a file total unless folder exclusions are enabled.

Raising **File count** manually also reserves room for folders, with a combined budget of at least 1.5 times the file limit, rounded down. Other profile budgets remain in effect. Choose **Adjust scan limits** in a partial result to reopen the target and start a fresh scan. If a project exceeds the largest profile, inspect smaller local folders separately and track coverage.

The coverage summary separates binary files, oversized files, line or script length limits and incomplete syntax checks. The review list can group adjacent matches of the same rule and confidence in a file. Select the group to see each finding ID, line and redacted evidence. Path hints suggest context only. Severity counts and both export formats include all individual findings.

Sentry holds the latest report summary in memory. An unnamed SQLite database stores the inventory and skipped entries, including relative paths, in temporary storage. Its disk budget is 2 GiB per report. The desktop reads 100 rows at a time. Closing Sentry or replacing a report releases its temporary database. During a new scan both databases can exist. Temporary storage is unencrypted.

Settings persist in the local WebView profile. History is off by default. Enabling it stores the last 20 summaries in plain text in `%LOCALAPPDATA%\dev.sentry.inspector\history.sqlite3`. This includes full target paths or public URLs, dates, status and counts. Disabling saves leaves existing entries in place. Clear them from History. Reusing a target fills the form without automatically starting a new scan.

### Exporting a report

In **Scan results**, select **Export report**, choose a format and select **Save as…**. Use a new filename in a local folder outside the inspected repository. The desktop rejects network drives, links, junctions, existing files and mismatched extensions.

- **Plain text (.txt)** includes coverage, skipped entries, findings with redacted evidence, dependency status and advisory results. It shows invisible control characters as escapes.
- **JSON (.json)** preserves the full engine report, including schema version, file inventory, scan limits and any GitHub snapshot or OSV data.

Both formats use the last completed scan, including partial results and findings hidden by filters. Export never reruns the scan or contacts GitHub or OSV. A cancelled scan leaves the previous report available. History entries are summaries and cannot regenerate old reports.

Exports are unencrypted. Review them before sharing. Relative filenames, package names and public repository metadata may reveal sensitive information. Redaction only covers recognized patterns. Clearing history does not delete exported files.

### Build from this trusted checkout

Use PowerShell 7.4+, Node.js 24, Rust stable for Windows x64 and a matching native C/C++ toolchain. The standard Windows setup uses Visual Studio C++ Build Tools with the Windows SDK. Build and validate the Python sidecar above first. Use a trusted toolchain and the checked-in lockfiles.

The reviewed preview uses the Windows GNU toolchain. See the [build inventory and prerequisites](RELEASING.md#1-prepare-a-trusted-build) for exact versions. For a different development environment, use `-Development` to label unreviewed inputs for local testing. Keep the Rust standard library license documentation installed.

~~~powershell
npm --prefix desktop ci
.\tools\build_desktop.ps1 -Installer
~~~

The script runs frontend and native tests, builds the embedded Tauri interface, verifies the copied engine and runtime hashes and writes `dist\Sentry-windows-x64.zip`. With `-Installer` it also uses Tauri's NSIS bundler to produce `dist\Sentry-Setup-x64.exe`. The first installer build may download the packaging tools. There is no separate web server. On a GNU toolchain, use a resource compiler that handles spaces in paths and a linker that preserves Tauri's Common Controls v6 manifest. Tauri stages the desktop engine with a [target-specific filename](https://v2.tauri.app/develop/sidecar/) and bundles its [runtime directory](https://v2.tauri.app/develop/resources/) with the nested grammar modules intact.

The native bridge exposes no shell command or general file access. The scanner job has a 1.5 GiB combined memory limit. Inventory and skipped entries travel individually with a 32 KiB row cap. The remaining summary has a 32 MiB limit. A large ZIP still needs memory for metadata. Scans can fail if memory or disk runs out. Analysis time limits remain cooperative. Runtime redistribution rights and validation on clean Windows 10 and 11 machines remain open.

### Stopping an inspection

Select **Cancel scan** during startup, analysis, download or advisory lookup. Sentry stops the Windows job containing this scan's launcher, engine and parser, then removes the private temporary directory. An accepted cancellation discards the pending report and skips the history write. Earlier reports remain available. A request that arrives after the engine has finalized its result cannot undo it. Cancellation also cannot retract requests already sent to GitHub or OSV.

Wait for confirmation before closing the window. Unexpected desktop termination closes the job handle but can leave temporary files behind.

### Automatic cleanup after an interruption

When the Windows desktop app starts, it checks its private scan area under the current Windows temporary directory in the background. No setting or administrator access is required. Each new scan gets a random folder under `dev.sentry.inspector-scans`. Its `work` subfolder holds temporary scanner files. The separate `owner.v1` marker records the folder name and both Windows directory identities. It contains no repository path, source code or findings.

Windows releases the scan's locks if the desktop exits unexpectedly. A later launch can reclaim the folder only after obtaining exclusive cleanup access and matching the marker to both directories. Other active scans, replaced folders, invalid markers and legacy unmarked folders are left alone. Recovery never follows links or junctions into other locations. It does not touch the selected repository, saved reports, history or standalone CLI folders.

Cleanup is best effort. Each startup examines at most 512 entries in the private scan area and processes up to 8,192 working entries across scans, with a depth limit of 24 directories. A locked file or unsafe entry can leave work pending for a later launch. Use a local Windows temporary path without links or junctions. Cleanup does not guarantee secure erasure.

### Desktop integration tests

From an interactive Windows session, run `.\tools\test_desktop.ps1` after building the portable ZIP. This offline test extracts a fresh copy, drives the native controls, cancels an inspection while a syntax worker is running, verifies cleanup and rescans synthetic fixtures. It also exercises the native save dialog and checks that text and JSON preserve partial coverage, exclude a synthetic credential and reflect the original scan when files change. It needs Windows accessibility support and a usable WebView2 runtime.

The suite puts the disposable Sentry window in the background before closing it. Windows may select a helper window when the order changes, so the test verifies the app window and its process before requesting a normal close. A passing test requires exit code zero within four seconds and no remaining scan helpers or scan directory. Forced cleanup counts as a test failure.

Add `-CrashRecovery` to simulate two abrupt exits during synthetic scans. The test interrupts only the disposable app copies, then verifies recovery on restart, junction isolation, preservation of unmarked files and normal shutdown. It works with both the portable ZIP and the extracted installer.

Run `.\tools\test_desktop.ps1 -Installer` with 7-Zip on PATH or provide the absolute path to 7z.exe using `-SevenZip`. It checks the extracted files against the release build and runs the same desktop scenarios. This test leaves installed applications and shortcuts alone. Test installation, upgrade and uninstallation on clean Windows machines before distribution.

The desktop tests also exercise a one-file cutoff and an adjusted rescan. To add a live scan, pass -GitHubSample followed by an authorized public owner/repository name. This contacts GitHub. The default suite stays offline.

For an authorized folder-heavy sample, add -GitHubProfile 'Large repository' -MinimumGitHubEntries 750001 to verify the desktop scans beyond the previous combined limit. The test checks the selected profile, inventory counts, early stops and temporary directory cleanup. Download size, timing and repository contents may change.

For a repository expected to contain only supported text files, add -RequireCompleteText to the live test. It fails on any skip, partial status or mismatch between inventoried and analyzed files. The offline desktop test also checks for a Unicode control after 70,000 characters and verifies that the file receives full coverage.

Add -Scale to exercise Deep with 100,000 disposable local text files instead of 201. The synthetic ZIP64 checks below generate small four-byte files. Add --fill-folders to fill the combined budget with explicit folders as well. This tests count boundaries and storage. Real projects can take longer to inspect.

~~~powershell
.\.venv\Scripts\python.exe -I -B tools\validate_large.py deep
.\.venv\Scripts\python.exe -I -B tools\validate_large.py large
.\.venv\Scripts\python.exe -I -B tools\validate_large.py large --fill-folders
cargo test --locked --manifest-path desktop\src-tauri\Cargo.toml -- --include-ignored
~~~

### Windows installer lifecycle

After building the installer from this trusted checkout, use **64-bit PowerShell 7.4 or later without administrator privileges**. Keep the generated Tauri NSIS scripts and compiler in the build tree. Use 7-Zip on PATH or supply `-SevenZip` with its full executable path.

~~~powershell
.\tools\test_installer.ps1
.\tools\test_installer.ps1 -Phase3 -Desktop
~~~

The first command uses the current package for both test versions. The second requires the archived `dist\phase-3\Sentry-Setup-x64.exe` matching the pinned checksum. It tests the change from a single-file scanner to the separate runtime directory. `-Desktop` runs the offline desktop suite against the upgraded installation and requires an interactive session with WebView2.

The test verifies the local setup checksum and builds two temporary installers from the generated NSIS scripts. The first uses the `0.1.0` baseline and the second uses the version embedded in the current setup. They register a real per-user Windows app temporarily under a unique test identity. The test redirects install locations, shortcuts and profile markers under `build` and disables WebView2 downloads. It checks installed file hashes, shortcut targets, a local scan, upgrade, reinstall of a missing grammar, a custom Unicode path and removal with and without test data. It also checks that unrelated files survive. The run removes its temporary registration and files on exit.

Before distribution, test the [exact beta packages](release/WINDOWS-TESTING.md) on clean Windows 10 and 11 systems. Cover the interactive setup and upgrade choices, launch from the Start menu, missing WebView2, upgrade with the app open, actual scan history and both uninstall choices from Windows Settings. Use disposable accounts for data removal.
