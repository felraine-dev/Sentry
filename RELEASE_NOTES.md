# Sentry 0.2.0 for Windows x64

**Private beta · unsigned · on hold for public release**

[About Sentry](README.md) · [Windows guide](guides/desktop.md) · [Package verification](#install-or-update)

Sentry helps you inspect a project before you run it. This beta introduces adjustable scan profiles, clearer progress for GitHub downloads and reports you can save for later review.

> **Keep these packages private.** They include SQLite 3.50.2, affected by [RUSTSEC-2026-0459](https://rustsec.org/advisories/RUSTSEC-2026-0459.html). Keep the local history database and its companion files under your control. Sentry stores history in its own database and reads repository files as data.
>
> The [release checklist](RELEASING.md) tracks the SQLite update, Windows testing and [Microsoft runtime redistribution terms](release/MICROSOFT-RUNTIME.md).

## What's new in 0.2.0

- **Find your way around.** The updated New scan screen brings the folder picker, scan limits and recent scans together. In the results, filter findings by severity and select one to read the evidence.
- **Choose a scan profile.** Standard covers everyday projects. Deep raises the limit to 100,000 files. Large repository supports up to 500,000 files and 1,050,000 combined entries. [Compare the limits](guides/desktop.md#scan-profiles) for time, downloads and file sizes.
- **Follow a GitHub scan.** See how many bytes have arrived and when Sentry starts validating the snapshot. A total appears when GitHub provides one.
- **Review related findings together.** Expand a group to see its individual lines and redacted evidence. Credential and bidirectional Unicode checks now cover long lines in smaller steps.
- **Save a report.** Export plain text or JSON from the last completed scan, including partial results and skipped entries. Saving an export does not trigger a rescan.
- **Recover from an interruption.** On startup, Sentry checks for abandoned scan folders it can identify as its own. Your selected repository and saved exports stay in place.

## Install or update

These instructions are for existing testers with a trusted copy. Windows cannot verify the publisher of the unsigned executables. [SmartScreen or Smart App Control](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) may warn or block them. Keep Windows protections enabled. Stop if Windows blocks the app or you cannot verify the source.

Several earlier private builds shared version **0.1.0**. The scanner now loads its runtime from a folder alongside the executable. Follow the update steps for your package below to avoid mixing versions.

Before opening either package, run the command for the file you have. Compare the SHA-256 digest with an independently trusted copy of this record. Stop if the value differs. A checksum supplied alongside an unsigned file cannot authenticate its publisher.

~~~powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Sentry-Setup-x64.exe
Get-FileHash -Algorithm SHA256 -LiteralPath .\Sentry-windows-x64.zip
~~~

These values identify the private 0.2.0 build with the cat and folder on the New scan screen. Earlier builds with the same version have different checksums.

| Windows x64 package | SHA-256 |
| --- | --- |
| `Sentry-Setup-x64.exe` | `238e38a8eccf511e9efe698e3cbb40c935af0c6778b834800bf0525ab3d6ac44` |
| `Sentry-windows-x64.zip` | `96562c2d1571edaab59cd801fd5344e4d2c318fcae6f233df1befe02b4cec9e5` |

| Package | How to use it |
| --- | --- |
| Sentry-Setup-x64.exe | Close Sentry and install for your account. When replacing a previous private build, uninstall it first, leaving data removal unchecked if you want to keep history. This avoids retaining files from an older runtime. |
| Sentry-windows-x64.zip | Extract the entire ZIP to a fresh trusted folder outside any repository being inspected. Open Sentry.exe there. Keep the runtime folder, loader, notices and source bundle together. |

The desktop requires Windows x64 and Microsoft Edge WebView2. The installer can contact Microsoft to install a missing runtime. The portable package assumes it is already installed. See [Microsoft’s WebView2 distribution guide](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution).

Check that the desktop sidebar or Windows file properties show **0.2.0**. From the trusted installation folder, you can also run `.\sentry-engine.exe --version`. Then follow the [first scan walkthrough](guides/desktop.md#start-your-first-scan).

## Privacy and removal

- Start with a local folder you are authorized to inspect. A GitHub scan sends the repository name and normal connection information to GitHub. Optional OSV checks send selected public package identifiers and exact versions. Sentry does not upload repository source for analysis.
- History is off by default. Enabling it saves up to 20 summaries locally, including target paths or URLs. Clear History to remove stored entries. Turning it off only stops future saves.
- Temporary data and exported reports are unencrypted. Check reports for sensitive filenames, package details and unrecognized secrets before sharing them.
- Remove an installed copy through Windows. Default removal preserves application data. Choosing to remove application data can clear settings and history shared by other copies. To remove a portable copy, close it and remove its extracted folder. Keep wanted exports elsewhere. Saved reports outside those folders remain yours to manage.

## Known limitations

This beta passed portable and isolated installer tests on a Windows 11 x64 development machine with WebView2 installed. Clean Windows 10 and 11 testing and interactive installer checks are pending. A changing directory, unsupported files, resource limits and unfamiliar code patterns can affect results. Static inspection can miss dangerous behavior and can flag benign code.

Check coverage and skipped files before acting on a report. Zero findings cannot establish that a project is safe.

## License and bundled components

Sentry's original code and documentation use the [MIT License](LICENSE), copyright © 2026 felraine-dev. Keep `LICENSE.txt`, `THIRD-PARTY-NOTICES.txt`, `Inter-LICENSE.txt` and `THIRD-PARTY-SOURCES.zip` beside `Sentry.exe`. See [what ships with Sentry](release/README.md) for the license and source details.
