# Sentry scanner and command-line reference

[About Sentry](../README.md) · [Windows app](desktop.md) · [Reports](#read-a-report) · [Detection rules](#language-aware-inspection) · [Advisory checks](#optional-osv-advisory-checks)

Use Sentry's command-line interface to inspect folders or public GitHub snapshots from PowerShell. The Windows desktop app includes its own scanner. You only need the following Python setup to run from source.

## Run from PowerShell

Start in the root of a trusted Sentry checkout, outside the folder you plan to inspect. Use Python 3.13 or later. Create Sentry's environment once with the following commands. They install Sentry's scanner and test dependencies. Never activate a target's environment or install its packages.

~~~powershell
py -3.14 -I -m venv .venv
.\.venv\Scripts\python.exe -I -m pip install --only-binary=:all: "packaging>=26,<27" "pytest>=8.4,<10" tree-sitter==0.27.0 tree-sitter-python==0.25.0 tree-sitter-javascript==0.25.0 tree-sitter-typescript==0.23.2 tree-sitter-bash==0.25.1 tree-sitter-powershell==0.26.4
~~~

List Sentry's rules and try a local inspection of Sentry's own `src` directory.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py rules list
.\.venv\Scripts\python.exe -I sentry.py scan .\src
.\.venv\Scripts\python.exe -I sentry.py scan .\src --format json
.\.venv\Scripts\python.exe -I sentry.py scan --help
~~~

Replace `.\src` with a quoted absolute path to a local directory you are authorized to inspect. Choose a folder that isn't changing. Avoid network shares and live, actively changing targets. Local archives are skipped. Treat commands in a target's README as untrusted text. To save JSON, choose a new private file outside the target and pipe the output to `Set-Content -Encoding utf8`. Reports can contain sensitive paths.

## Scan profiles

See [the full profile limits](desktop.md#scan-profiles) for file counts, time and storage budgets. Use `--profile standard`, `--profile deep` or `--profile large` with either `scan` or `github`. Explicit numeric flags override individual preset values. Without a named profile the CLI uses Standard limits and shares the analysis timer with the download unless you supply `--max-download-seconds`.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py scan .\src --profile deep --format json
.\.venv\Scripts\python.exe -I sentry.py scan .\src --profile large `--progress`
~~~

Use `--exclude-generated` to skip build and dependency directories. See [the exclusions](desktop.md#scan-profiles) before enabling it. GitHub archive validation and download limits still apply to the whole snapshot.

## Inspect a public GitHub repository

Use the `github` command with a public HTTPS repository URL. The `scan` command only accepts local paths.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py github https://github.com/octocat/Hello-World
.\.venv\Scripts\python.exe -I sentry.py github https://github.com/octocat/Hello-World --format json
.\.venv\Scripts\python.exe -I sentry.py github --help
~~~

Only the default branch is supported. No authentication, private repositories, branch links, arbitrary download URLs, cookies, Git, hooks, checkouts or submodule initialization. The request discloses the owner, repository name and normal connection metadata to GitHub. Sentry contacts api.github.com directly and accepts only the expected same-repository HTTPS redirect to codeload.github.com. DNS answers must be public. Direct connections may fail behind mandatory proxies. Rate limits and unavailable repositories return exit 2. OSV remains a separate opt-in.

Sentry reads the [GitHub ZIP snapshot](https://docs.github.com/en/rest/repos/contents#download-a-repository-archive-zip) through a temporary file in a fresh temporary directory. It validates the index before invoking analysis. Member paths are virtual and never written to disk. Temporary storage is released on return, error or handled interruption. Abrupt termination or power loss may prevent cleanup.

| Limit | Default |
|---|---:|
| `--max-download-bytes` | 33,554,432 (32 MiB) |
| `--max-extracted-bytes` | 67,108,864 (64 MiB across entries) |
| `--max-zip-ratio` | 200 per member |
| `--max-file-bytes` | 1,048,576 (1 MiB) |
| `--max-seconds` | 60 shared by fetch, validation and analysis unless a separate download budget is set |
| `--max-download-seconds` | Optional. When supplied, `--max-seconds` covers archive validation and analysis |

The ZIP must use stored or DEFLATE entries and one wrapper directory. Sentry accepts single-volume ZIP64 with a fixed-size end record and contiguous locator. Split volumes, encryption, unsafe paths, aliases, links, special files and violations of archive limits reject the snapshot. The hard ceilings are 1,050,000 entries plus the wrapper directory, a 160 MiB index and 128 levels of nesting. Sentry validates the entire bounded index before inspecting file contents. Oversized files still count toward expansion limits. They are listed and skipped without decompressing them. Nested archives stay opaque.

If the file count limit is reached, the report retains earlier findings and shows partial coverage. After archive validation, `coverage.snapshot_files` gives the total number of regular files, while `coverage.files_found` counts those inventoried. Local scans may stop before the total is known. The Skipped list records the stop point once. It cannot enumerate every file beyond that point.

Use `--progress` for JSON events on stderr. GitHub events distinguish contacting the API, waiting for the snapshot, receiving bytes and validating the archive. The total is null if GitHub omits the length. Source metadata includes `download_ms`. Coverage duration includes the download and excludes optional OSV requests. CLI deadlines are cooperative and blocking system calls can overrun them.

The JSON source object contains the repository, HEAD reference, download byte count and archive SHA-256. HEAD can move. The digest identifies the downloaded bytes and is not a signature or a Git commit ID. If parsing JSON in PowerShell 7, use ConvertFrom-Json -AsHashtable to preserve the empty extension key for extensionless files.

## Read a report

Check coverage before reviewing the findings. A completed scan can contain findings. A partial scan may leave important files unanalyzed.

| Exit code | Meaning |
| --- | --- |
| `0` | Traversal completed. Review the findings and coverage. |
| `1` | Coverage or an optional advisory check was incomplete. Read the available results and skipped entries. |
| `2` | Input or command syntax was invalid, or a fatal error prevented the scan. Check standard error for command syntax errors. |

- Read coverage and skipped entries first. Counts include observed regular files even if their content was skipped. Directory counts exclude the root. A skipped directory represents an uncounted subtree. Early stops omit unknown entries. Text coverage requires completion of the applicable checks. A partial file can still generate findings.
- JSON includes file paths, roles, extensions, language hints, sizes, findings, limits, skips and coverage. Language hints use suffixes. Each finding includes severity, confidence, redacted evidence, an explanation, possible impact and a review action. A null line identifies file-level or parsed manifest evidence.
- Partial coverage is expected in many repositories. Sentry skips .git directories, links, archives, binary files, invalid UTF-8 and oversized files. Sentry ignores `.gitignore` rules. JSON with duplicate keys is considered invalid. Relative paths over 1,024 characters are skipped.
- Credential and bidirectional Unicode checks cover long lines in 16,384-character steps. The scanner checks its deadline between steps and looks ahead up to 260 characters so a token can cross a boundary. Each of these rules reports its first match per physical line.
- Agent instruction and Markdown comment checks still read at most 16,384 characters per line. The lifecycle script parser skips decoded commands longer than 16,384 characters. Sentry reports partial coverage when these limits apply.
- The CLI spools inventory and skipped rows to temporary storage as needed. The extension summary groups new suffixes after 10,000 distinct extensions under `[other]`. The inventory keeps each file's extension. Use `scan --help` for overrides. Raising limits increases memory, disk and time exposure. The deadline is cooperative.

## Language-aware inspection

Sentry uses pinned Tree-sitter grammars for Python, JavaScript/JSX, TypeScript/TSX, Bash and PowerShell. Re-run the trusted installation command above when upgrading an older environment. Common extensionless scripts are recognized by their first interpreter line. Sentry never invokes that interpreter. Decoded npm lifecycle commands are inspected as Bash fragments, which may differ from the actual shell on Windows.

| Signal | Review focus |
|---|---|
| RUN001–RUN003 | Adjacent download and interpreter pipeline stages, evaluation calls, hidden PowerShell processes |
| RUN004 | Nonconstant shell commands in Python or Node.js |
| RUN005–RUN006 | Evaluation of directly nested decoded data or network responses |
| JS001, PY001, PS001 | JavaScript Function construction, Python pickle loading, explicit PowerShell execution policy bypass |
| ENC001–ENC002 | Encoded PowerShell command arguments and long encoded literals supplied to selected decoders |
| FS001–FS002 | Recursive removal targeting literal filesystem roots |

Syntax findings use source `sentry.tree-sitter` and one-based inclusive line ranges. Hook evidence names the script instead of guessing a manifest line. Comments and quoted examples alone do not trigger call rules. Credential and Unicode checks still inspect raw text. The analyzer recognizes selected aliases and direct call shapes. It does not prove reachability, resolve every shadowed name, trace variables across files or execute dynamic content. Review matches in context.

The scanner starts one trusted Python parser worker on demand per scan. Only the grammar choice and source text travel to the worker over local pipes. It has the same OS permissions as the scanner. A separate process helps contain parser crashes but provides no OS security sandbox. Syntax input is limited to 256 KiB, 60,000 tree nodes and 2,048 matches per request. An exchange has up to three seconds within the remaining scan deadline. After three worker failures further requests are skipped. Parser errors and limits produce partial coverage, and available text findings are retained.

## Agent instructions and settings

Sentry recognizes `AGENTS.md` and its override, Claude instructions and settings, Cursor rules, Copilot instructions and prompts, `SKILL.md`, Gemini guidance, Codex project settings and common MCP JSON files. The inventory field `agent_kind` distinguishes instructions, claude-settings, codex-settings and mcp. Detection is deterministic and offline. No target-supplied instruction, environment reference, command, host or link is followed.

| Rules | Review focus |
|---|---|
| AI001–AI005 | Requests to transfer secrets, override safeguards, send project data externally, delete important data or expose credentials |
| AI006–AI008 | Permissive settings, configured command hooks and non-loopback HTTP hooks |
| MCP001–MCP002 | Package runners, inline interpreters and other local server commands |
| MCP003–MCP004 | Non-loopback endpoints and possible literal credentials in environment or header fields |

Instruction checks use short English action-and-target patterns, simple negation, a one-line lookahead and limited Unicode folding. They also examine HTML comments in Markdown and selected Claude prompt hooks. Read each result in context. Examples and cautions can still trigger a match, and indirect, encoded or multilingual requests can be missed.

Structured checks inspect selected fields in strict JSON or TOML up to 131,072 characters. They report a signal once per rule per file without disclosing server names, commands, URLs or field values. File-level findings have no guessed line numbers. The checks do not establish that a client trusts the configuration or would launch a server. Explicit loopback IPs and localhost are treated as local without DNS. Client-specific extensions such as JSON with comments are outside the supported grammar.

## Dependency inventory

The JSON dependencies array lists npm declarations and package-lock v2/v3 entries separately. Only plain numeric major.minor.patch npm versions are recognized as exact. The default `--max-dependencies` limit is 10,000 entries.

Python `requirements.txt` entries use PyPA packaging. Sentry normalizes names and records single public `==` pins. Ranges, wildcards, local versions and named direct URLs remain unresolved. Markers are flagged as conditional and never evaluated. Options, includes, unsupported lines and declarations over 2,048 characters cause partial coverage. No package manager, included path or URL is invoked. Raw specifications are omitted. Exact versions start unchecked.

For `pyproject.toml`, Sentry inventories static project dependencies, optional extras, build-system requirements and dependency groups. Groups are visited once without expanding includes. The TOML parser accepts at most 131,072 characters. Dynamic declarations and Poetry-specific dependency tables are reported as incomplete. Other tool-specific tables are outside coverage. These entries describe possible requirements. The scanner does not check which packages are installed.

## Optional OSV advisory checks

Local scans and previews are offline. A GitHub preview downloads a fresh snapshot without querying OSV. Replace the example path with the local folder you want to inspect. Start by reviewing the exact versions available for lookup.

~~~powershell
$target = 'C:\Path\To\Repository'
.\.venv\Scripts\python.exe -I sentry.py scan $target `--osv`-preview
~~~

Choose only public packages whose names and versions you are willing to disclose. Sentry cannot determine whether an internal package shares a name with a public package. Private coordinates can appear in your local preview. Never paste a command supplied by a repository.

The example below works only when the preview contains both example coordinates. Replace them with your selections. Repeat `--osv` for up to 50 entries. The complete selection is checked against a fresh scan before any request. An unknown label cancels the request. No wildcard or automatic approval is supported.

~~~powershell
.\.venv\Scripts\python.exe -I sentry.py scan $target `--osv` 'PyPI:jinja2@2.4.1' `--osv` 'npm:lodash@4.17.20' --format json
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

The offline preview is in `osv_preview`. For selected rows, `osv_key` points to an entry in `osv.results`. Matching rows share the full advisory ID list. OSV001 groups each coordinate by manifest path and includes up to three references. Its informational label means advisory severity was not retrieved. Verify package origin, applicability and actual usage before taking action. A match does not prove installation or exploitability.

The online step follows the local scan and has its own cooperative 15-second budget, five-second socket timeout, three-page cap, 1 MiB response limit per page and 500 IDs per coordinate. Redirects are rejected. A failed lookup or truncated findings list causes partial status and exit 1 while preserving local results. Check `osv.omitted_findings` if the findings limit was reached. Invalid selections return exit 2. Local `coverage.duration_ms` excludes online time.

## Local filesystem boundaries

The scanner opens the root one component at a time and keeps a directory handle throughout traversal. Windows uses handle-based enumeration and relative opens with reparse protection. POSIX uses directory descriptors and no-follow opens. The Windows backend is tested on local NTFS. Other filesystems may return partial coverage or fail to open.

On supported Windows 11 systems, Sentry can query [file metadata](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-file_stat_basic_information) relative to the open parent directory. This avoids two additional opens for each ordinary file. The scanner still checks the volume, file identity, link count, size and modification time before accepting data, including a fresh check of the name after reading. Windows 10 and systems without a usable query result retain the checked handle path. Links and offline files remain excluded.

Reparse points, symbolic links, hard-linked files, repeated directories, device changes and detected offline placeholders are skipped. File identity, size, modification time and link count are checked around reads. Reads are charged to the byte budget even if discarded due to a detected change. If the tree changes, review skipped paths and repeat the scan on a stationary copy.

Traversal observes files at different times. Same-volume mounts, concurrent changes that preserve file metadata, filesystem drivers and blocking OS calls remain limitations. Avoid network folders, cloud placeholders, live adversarial trees and scanning from inside the target. Local archive files are skipped.
