# Sentry 0.2.0 for Windows x64

**First beta · unsigned · private candidate**

Windows cannot verify the publisher of these unsigned Sentry executables. [SmartScreen or Smart App Control](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) may warn or block them. Keep your security protections enabled. Stop if Windows blocks the app or you cannot verify the source.

Keep these Windows builds private while [Microsoft runtime redistribution rights and recipient terms](release/MICROSOFT-RUNTIME.md) remain unconfirmed.

**Security hold.** These packages include SQLite 3.50.2, affected by [RUSTSEC-2026-0459](https://rustsec.org/advisories/RUSTSEC-2026-0459.html). Keep the local history database and its companion files under your control. Sentry reads repository files as data and uses its own databases. The [release checklist](RELEASING.md) tracks the update and retesting.

Inspect before you execute.

Sentry inspects local folders and public GitHub snapshots without running repository code. Review the evidence and skipped files before deciding whether to use a project. Zero findings cannot establish safety.

## Changes since Phase 3

- The desktop, scanner and Windows installer now identify this build as **0.2.0**. Check the desktop sidebar, Windows file properties or run `.\sentry-engine.exe --version` from a trusted installation folder.
- Sentry's original code and documentation use the [MIT License](LICENSE), copyright (c) 2026 felraine-dev. The installer and portable ZIP include the license alongside the third-party materials.
- Save the last completed scan as text or JSON. Reports preserve skipped entries and incomplete coverage. Exporting does not rerun the scan.
- Choose Standard, Deep or Large repository. The largest profile allows up to 500,000 files and 1,050,000 combined entries. Download, expansion, time and analysis limits still apply independently.
- Follow snapshot download progress, review long lines and inspect grouped findings. Startup can reclaim abandoned scan directories after an interruption.
- The desktop scanner now loads an adjacent runtime folder. The installer and ZIP include the third-party notices and matching source archives.

## Install or update

Several older private builds shared version **0.1.0**. When moving from one of them to **0.2.0**, follow the instructions below to avoid retaining obsolete files. Obtain the expected digest from the trusted person who supplied this preview. The adjacent checksum file helps detect accidental changes. It cannot authenticate an unsigned download by itself.

~~~powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Sentry-Setup-x64.exe
Get-FileHash -Algorithm SHA256 -LiteralPath .\Sentry-windows-x64.zip
~~~

Verify the file before opening it. These SHA-256 values identify the current private candidate. Compare against a trusted copy of this record. Stop if the value differs or the source is uncertain.

| Windows x64 package | SHA-256 |
| --- | --- |
| `Sentry-Setup-x64.exe` | `0fdca5f2ee78d725caafd52d79769528531ed92c0286d9e909ab5a720e8e96af` |
| `Sentry-windows-x64.zip` | `f95f5bbde93c085f06acb84e272e4e86ecc620d162dc3ecf424f05ec8f9f8a41` |

| Package | How to use it |
| --- | --- |
| Sentry-Setup-x64.exe | Close Sentry and install for your account. When replacing a previous private build, uninstall it first, leaving data removal unchecked if you want to keep history. This avoids retaining files from an older runtime. |
| Sentry-windows-x64.zip | Extract the entire ZIP to a fresh trusted folder outside any repository being inspected. Open Sentry.exe there. Keep the runtime folder, loader, notices and source bundle together. |

The desktop requires Windows x64 and Microsoft Edge WebView2. The installer can contact Microsoft to install a missing runtime. The portable package assumes it is already installed. See [Microsoft’s WebView2 distribution guide](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution).

## Privacy and removal

- Start with a local folder you are authorized to inspect. A GitHub scan sends the repository name and normal connection information to GitHub. Optional OSV checks send selected public package identifiers and exact versions. Sentry does not upload repository source for analysis.
- History is off by default. Enabling it saves up to 20 summaries locally, including target paths or URLs. Clear History to remove stored entries. Turning it off only stops future saves.
- Temporary data and exported reports are unencrypted. Check reports for sensitive filenames, package details and unrecognized secrets before sharing them.
- Remove an installed copy through Windows. Default removal preserves application data. Choosing to remove application data can clear settings and history shared by other copies. To remove a portable copy, close it and remove its extracted folder. Keep wanted exports elsewhere. Saved reports outside those folders remain yours to manage.

## Known limitations

This beta passed portable and isolated installer tests on a Windows 11 x64 development machine with WebView2 installed. Clean Windows 10 and 11 testing and interactive installer checks are pending. A changing directory, unsupported files, resource limits and unfamiliar code patterns can affect results. Static inspection can miss dangerous behavior and can flag benign code.

See [the user guide](README.md) for scan settings and limitations. **LICENSE.txt** contains Sentry's MIT terms. Keep it with **THIRD-PARTY-NOTICES.txt**, **Inter-LICENSE.txt** and **THIRD-PARTY-SOURCES.zip** beside Sentry.exe. The source ZIP contains the five corresponding MPL 2.0 dependencies in their original .crate format.
