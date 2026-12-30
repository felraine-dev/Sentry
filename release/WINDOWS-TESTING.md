# Windows compatibility checks

Private test material for the publisher's own machines. Keep the kit and results internal. Do not publish or forward this folder. A passing smoke test covers the package and scan host. It leaves the interactive checks below open.

## Prepare and check the kit

On the trusted build machine run `.\.venv\Scripts\python.exe -I -B tools\prepare_compatibility.py` after verifying the unsigned release. Supply `--seven-zip` if needed. Use the default unsigned kit for the first beta, version 0.2.0. For a future signed release, use `--signed` with the matching unsigned build and local signing record present. Preserve the two hashes printed at preparation time in a separate trusted record. The kit contains the unmodified installer, portable ZIP, manifest, test script and this guide. Never use a kit from an untrusted repository.

Use a disposable Windows client snapshot under a standard user account with no Sentry installation, prior app data, Python, Node, Rust or developer tools. Copy the whole kit to a short, writable, local NTFS path on the test machine. Keep the build machine's folders disconnected while running the tests. Record the image identifier, edition, patch level and snapshot state separately. Use 64-bit Windows PowerShell 5.1 or PowerShell 7. Keep security controls enabled.

From the kit directory, compare these hashes with the trusted record before running the script.

~~~powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\test_windows.ps1, .\manifest.json
~~~

Set `$manifest` to the independently recorded manifest SHA-256. Set `$target` to `'Windows10'` on 22H2 x64 or `'Windows11'` on a Windows 11 x64 client. Pass `-PublisherThumbprint` with the independently approved signer on signed runs only.

~~~powershell
.\test_windows.ps1 -ManifestSha256 $manifest -Target $target -Environment Disposable
~~~

The script checks the actual OS build and package hashes, extracts a fresh portable copy and exercises the scanner through Sentry.exe with only System32 on its search path. It reads one inert Python example in a Unicode path, requires complete coverage and RUN002, and confirms the file did not change. It checks the [WebView2 registration](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) separately. The kit never runs the installer automatically.

After manually installing Sentry, repeat the command with `-Installed`. It verifies the registered per-user path and installed payload. Run this check before adding unrelated files to the app directory. Keep each `result-*.json` with the run notes. The environment label is an operator declaration. Only a fresh image or restored clean snapshot qualifies. The default label is `Development`.

## Interactive release matrix

Repeat on both Windows families. Use a supported servicing arrangement for [Windows 10](https://learn.microsoft.com/en-us/lifecycle/products/windows-10-home-and-pro). Test the exact installer and ZIP intended for distribution. Use only harmless local fixtures and the publisher's verified upgrade baseline. Disconnect networking unless testing the Microsoft bootstrapper. Restore the snapshot between scenarios.

| Scenario | Expected evidence |
| --- | --- |
| Fresh portable, WebView2 present | Extract the ZIP to a path with spaces. Launch the UI, confirm the version and ready state, scan a synthetic file, confirm history defaults off and export both formats. Verify cancellation and exit. |
| Per-user setup | Inspect English button labels, upgrade options and publisher prompts. Verify no unexpected elevation, both shortcuts, Start menu launch, registration and the installed smoke test. Check a second install with a Unicode path and shortcuts off. |
| Upgrade and repair | Use a trusted earlier version. Enable history and save a synthetic scan. Start the upgrade with Sentry open. Test cancel and retry, version choices, shortcut targets, prior history and a new scan. Verify rollback choices separately. Confirm a same-version repair restores a missing grammar in the disposable image. |
| Missing WebView2 | Where a clean image genuinely lacks the runtime, record the initial registry state, portable behavior, offline setup failure and online bootstrapper recovery. Verify the runtime and app after setup. Check update mode separately. Windows 11 normally includes WebView2. Never remove a system runtime or falsify registration. Record an unavailable scenario explicitly. |
| Uninstall from Settings | Verify both choices on independent runs. Check default retention after reinstall, explicit removal of synthetic history and settings, unrelated files left intact, and removal of registration, shortcuts and the app. |
| Final identity | Compare the setup and ZIP hashes to the independent release record. Confirm the expected signature state of Sentry's setup, both desktops, scanner and uninstaller. For signed runs also check the approved signer and timestamps. Record security prompts or blocks without disabling protections. Verify exit and cleanup after use. |

Collect installed and portable results from both OS families for the same candidate. The unsigned first beta needs all four results. An OS block is an unresolved compatibility issue. Confirm publisher, redistribution and publication approvals independently. The kit does not grant release permission.
