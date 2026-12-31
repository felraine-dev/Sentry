# Using Sentry on Windows

[About Sentry](../README.md) · [Scan profiles](#scan-profiles) · [Results](#read-your-results) · [Exports](#export-a-report) · [History](#history-and-storage)

Sentry helps you review a project before you install dependencies, run a script or give a coding agent access to the folder.

> **Private beta 0.2.0** is unsigned and on a [security hold](../RELEASING.md). These steps are for people who already have a trusted internal copy. Check the [Windows package instructions and checksums](../RELEASE_NOTES.md#install-or-update) before opening it. Keep Windows security protections enabled.

## Start your first scan

Open **Sentry** and select **New scan**. Pick a project you have permission to inspect.

| If you have… | Choose | What happens |
| --- | --- | --- |
| A folder on your PC | **Local folder** → **Browse** | Sentry reads the folder in place. You can stay offline. |
| A public GitHub link | **GitHub URL** | Sentry downloads a temporary ZIP of the default branch. You can inspect it without cloning it first. |

For a local scan, use a folder that isn't changing. Avoid network shares, cloud placeholders and folders with active builds. For GitHub, enter a link such as `https://github.com/octocat/Hello-World`. Private repositories and links to individual files or branches are unsupported. GitHub receives the repository name and normal connection information, including your IP address.

Choose **Standard** for a first look, then select **Start scan**. Sentry reads files without running project code, installing packages or following instructions in the repository. Your original files stay in place.

## Read your results

1. **Check coverage.** Compare the number of files found with the number of text files analyzed. A partial result can still contain useful findings. Open **Skipped** to see which files or folders need separate review.
2. **Open Findings.** Select a result to see its file, line when available, redacted evidence, potential impact and recommended action. Expand a group to see the individual matches.
3. **Check Inventory.** Look for unexpected executables, setup scripts, manifests and agent configuration. A filename or language label gives context only.
4. **Review Dependencies.** Look for unresolved or unchecked versions. You can finish your review offline or choose specific packages for an advisory lookup.

**Severity** describes the potential impact. **Confidence** describes how strongly the evidence matches the rule. For example, Sentry can be highly confident that an npm install hook exists while assigning it low severity. Follow the hook to the referenced file and read what it does before installing.

**Zero findings cannot establish safety.** Sentry can miss unfamiliar behavior, code outside its supported languages and actions that depend on runtime inputs. A skipped directory can contain many files that never entered the inventory.

## Scan profiles

The profiles change resource limits. They use the same detection rules. Choose a profile on **New scan** or in **Settings**. If you customize **Scan limits**, selecting a profile again restores its numeric defaults and keeps your history and exclusion choices.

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

File and folder limits apply together. A project with 90,000 files and 70,000 folders fits the **Deep** file limit but exceeds its 150,000 combined entries. Choose **Large repository** for that project. A long path or large number of folders can also increase the ZIP index size.

Each limit applies independently. The default ceilings also include a 200-fold compression ratio, 32 levels of nesting, 2,000 findings and 10,000 dependency entries. Larger scans can need more memory and temporary disk space.

**Exclude build and dependency folders** is off by default. Turning it on skips `node_modules`, `.venv`, `__pycache__`, `dist`, `build`, `target` and `vendor`, ignoring case. Each excluded subtree appears once in **Skipped**. Exclusions can hide relevant files. They do not reduce GitHub download size or bypass archive checks.

## When a scan stops early

| What you see | What to check |
| --- | --- |
| Downloading with no files counted | File counting starts after the GitHub snapshot arrives. Progress shows bytes received. A percentage appears only when GitHub supplies a total. |
| File or folder limit | Select **Adjust scan limits** to reopen the target. Choose a larger profile or inspect smaller local folders separately. Track which folders you cover. |
| Oversized file or incomplete text checks | Read the reason under **Skipped**. Raising the file size limit can help with large files. Parser and line limits apply separately. |
| Download stalls | The Windows app can stop a download after 20 seconds without progress, even with a longer overall budget. Check connectivity and try again later. |
| Analysis times out | Choose a longer **Analysis time** or scan a smaller local folder. Download time has its own budget. |

Increasing **File count** manually also reserves room for folders. The combined budget is at least 1.5 times the file limit, rounded down. GitHub scans validate the entire ZIP index before analysis, including entries that will be skipped. A rejected archive may have no report. See the [scanner limits](scanner.md#inspect-a-public-github-repository) for details.

## Check dependencies with OSV

In **Dependencies**, select **Check selected versions with OSV**. Review the list, choose up to 50 public packages and confirm the rescan. Sentry sends the ecosystem, name and exact version of each selected package to `api.osv.dev`. OSV also sees your IP address. Leave private package names unselected.

A GitHub rescan downloads the default branch again. It may have changed since your first scan. An advisory match means the version appears in the database. Check whether the project uses the affected component. An unresolved version, an unchecked dependency and a failed lookup all leave different gaps. See [dependency statuses](scanner.md#reading-schema-11).

## Export a report

In **Scan results**, select **Export report**, choose a format and select **Save as…**. Use a new filename in a local folder outside the inspected repository. The desktop rejects network drives, links, junctions, existing files and mismatched extensions.

- **Plain text (.txt)** includes coverage, skipped entries, findings with redacted evidence, dependency status and advisory results. It shows invisible control characters as escapes.
- **JSON (.json)** preserves the full engine report, including schema version, file inventory, scan limits and any GitHub snapshot or OSV data.

Both formats use the last completed scan, including partial results and findings hidden by filters. Export never reruns the scan or contacts GitHub or OSV. A cancelled scan leaves the previous report available. History entries are summaries and cannot regenerate old reports.

Exports are unencrypted. Review them before sharing. Relative filenames, package names and public repository metadata may reveal sensitive information. Redaction only covers recognized patterns. Clearing history does not delete exported files.

## History and storage

Settings persist in the local WebView profile. History is off by default. Enabling it stores the last 20 summaries in plain text in `%LOCALAPPDATA%\dev.sentry.inspector\history.sqlite3`. This includes full target paths or public URLs, dates, status and counts. Disabling saves leaves existing entries in place. Clear them from History. Reusing a target fills the form without automatically starting a new scan.

Sentry holds the latest report summary in memory. An unnamed SQLite database stores the inventory and skipped entries, including relative paths, in temporary storage. Its disk budget is 2 GiB per report. The desktop reads 100 rows at a time. Closing Sentry or replacing a report releases its temporary database. During a new scan both databases can exist. Temporary storage is unencrypted.

## Cancel a scan

Select **Cancel scan** during startup, analysis, download or advisory lookup. Sentry stops the Windows job containing this scan's launcher, engine and parser, then removes the private temporary directory. An accepted cancellation discards the pending report and skips the history write. Earlier reports remain available. A request that arrives after the engine has finalized its result cannot undo it. Cancellation also cannot retract requests already sent to GitHub or OSV.

Wait for confirmation before closing the window. Unexpected desktop termination closes the job handle but can leave temporary files behind.

## Cleanup after an interruption

When the Windows desktop app starts, it checks its private scan area under the current Windows temporary directory in the background. No setting or administrator access is required. Each new scan gets a random folder under `dev.sentry.inspector-scans`. Its `work` subfolder holds temporary scanner files. The separate `owner.v1` marker records the folder name and both Windows directory identities. It contains no repository path, source code or findings.

Windows releases the scan's locks if the desktop exits unexpectedly. A later launch can reclaim the folder only after obtaining exclusive cleanup access and matching the marker to both directories. Other active scans, replaced folders, invalid markers and legacy unmarked folders are left alone. Recovery never follows links or junctions into other locations. It does not touch the selected repository, saved reports, history or standalone CLI folders.

Cleanup is best effort. Each startup examines at most 512 entries in the private scan area and processes up to 8,192 working entries across scans, with a depth limit of 24 directories. A locked file or unsafe entry can leave work pending for a later launch. Use a local Windows temporary path without links or junctions. Cleanup does not guarantee secure erasure.
