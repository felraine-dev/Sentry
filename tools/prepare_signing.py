"""Rehearse by default. Build separate signed Windows candidates only on explicit request."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_release import (DIST, NATIVE, PORTABLE, ROOT, SETUP, check_installer_script,
                            check_windows_version, digest, installer_binary, package_hashes,
                            portable_files, require, setup_files, verify_unsigned)

HELPER = ROOT / "tools/windows_signature.ps1"
TARGET = NATIVE / "target"
APP = "Sentry.exe"
ENGINE = "sentry-engine.exe"


def signing_environment(args, work):
    # Passing options alone or inheriting environment variables cannot opt in.
    env = os.environ.copy()
    for key in ("SENTRY_SIGNTOOL", "SENTRY_SIGNER", "SENTRY_TIMESTAMP"):
        env.pop(key, None)
    env.update(TEMP=str(work), TMP=str(work), TMPDIR=str(work))
    options = args.sign_tool, args.thumbprint, args.timestamp_url
    if args.sign:
        require(all(options), "Signing requires SignTool, an approved thumbprint and a timestamp URL")
        env.update(SENTRY_SIGNTOOL=str(args.sign_tool.resolve(strict=True)),
                   SENTRY_SIGNER=args.thumbprint, SENTRY_TIMESTAMP=args.timestamp_url)
    else:
        require(not any(options), "Signing options require explicit --sign")
    return env


def authenticode(env, action, path=None):
    command = ["pwsh.exe", "-NoProfile", "-NonInteractive", "-File", HELPER, "-Action", action]
    if path:
        command.extend(["-Path", path])
    subprocess.run(command, env=env, check=True)


def stage_payload(work, portable, installed):
    source = work / "portable"
    with ZipFile(DIST / PORTABLE) as archive:
        for name, expected in portable.items():
            # Write only paths from the verified local inventory.
            require(not Path(name).drive and "\\" not in name and
                    all(part not in ("", ".", "..") and ":" not in part for part in name.split("/")),
                    "Unsafe staged package path")
            data = archive.read(name)
            require(sha256(data).hexdigest() == expected, f"Changed ZIP input {name}")
            file = source / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
    desktop = work / "installed" / APP
    desktop.parent.mkdir()
    desktop.write_bytes(installer_binary((source / APP).read_bytes()))
    require(digest(desktop) == installed[APP], "Wrong NSIS desktop input")
    return source, desktop


def nsis_script(template, source, desktop, expected, sign):
    """Use the trusted Tauri template, redirecting each file to an isolated copy."""
    check_installer_script(template)
    require(not re.search(r'[$"\r\n]', str(source) + str(desktop)), "Unsupported NSIS staging path")
    require(template.count('!define OUTFILE "nsis-output.exe"') == 1 and
            template.count('!define OUTFILE ') == 1 and
            template.count('!define UNINSTALLERSIGNCOMMAND ""') == 1 and
            template.count('File "${MAINBINARYSRCPATH}"') == 1, "Review changed Tauri template")
    template, count = re.subn(r'(?m)^!define MAINBINARYSRCPATH "[^"\r\n]+"$',
                              lambda _: f'!define MAINBINARYSRCPATH "{desktop}"', template)
    require(count == 1, "Review the NSIS application path")
    seen = {APP}

    def replace_file(match):
        name = match[2].replace("\\", "/")
        require(name in expected and name not in seen, f"Unexpected NSIS input {name}")
        seen.add(name)
        return f'{match[1]}"{source / name}"'

    template = re.sub(r'(?m)^( +File /a "/oname=([^"\r\n]+)" )"[^"\r\n]+"$', replace_file, template)
    require(seen == set(expected), "Missing NSIS payload files")
    # Only fixed command text enters NSIS. No certificate or URL interpolation.
    pattern = r'(?m)^!if "\${UNINSTALLERSIGNCOMMAND\}" != ""\n  !uninstfinalize [^\n]+\n!endif$'
    action = "SignUninstaller" if sign else "Capture"
    hook = ("!uninstfinalize 'pwsh.exe -NoProfile -NonInteractive -File windows_signature.ps1 "
            f'-Action {action} -Path "%1"\' = 0')
    template, count = re.subn(pattern, lambda _: hook, template)
    require(count == 1 and template.count("!uninstfinalize") == 1, "Review NSIS signing hook")
    return template


def build_installer(work, source, desktop, expected, env, sign):
    stage = work / "nsis"
    # Only Tauri source files belong here, never leftover tools or executables.
    template = TARGET / "release/nsis/x64"
    for file in template.rglob("*"):
        if file.is_file() and file.suffix in (".nsi", ".nsh"):
            dest = stage / file.relative_to(template)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
    script = stage / "installer.nsi"
    text = nsis_script(script.read_text("utf-8-sig"), source, desktop, expected, sign)
    script.write_text(text, encoding="utf-8-sig")
    shutil.copyfile(HELPER, stage / HELPER.name)
    compiler = TARGET / ".tauri/NSIS-3.13/makensis.exe"
    plugins = TARGET / ".tauri/NSIS-plugins/nsis_tauri_utils-0.6.1/Plugins/x86-unicode"
    subprocess.run([compiler, "/V2", f"/DADDITIONALPLUGINSPATH={plugins}", script],
                   cwd=stage, check=True, env=env)
    uninstaller = stage / "uninstall.exe"
    require(uninstaller.is_file() and uninstaller.stat().st_size > 0, "Missing NSIS uninstaller")
    if sign:
        authenticode(env, "Verify", uninstaller)
    return stage / "nsis-output.exe", uninstaller


def prepare(work, args):
    env = signing_environment(args, work)
    if args.sign:
        authenticode(env, "Preflight")
    version, portable, installed = verify_unsigned(args.seven_zip, args.runtime_references)
    env["SENTRY_VERSION"] = version
    source, desktop = stage_payload(work, portable, installed)
    if args.sign:
        # Sign the scanner once. The NSIS and portable desktop binaries differ.
        for file in (source / ENGINE, source / APP, desktop):
            authenticode(env, "Sign", file)
        installed[APP] = digest(desktop)
        portable[APP] = digest(source / APP)
        installed[ENGINE] = portable[ENGINE] = digest(source / ENGINE)

    output = work / "candidate"
    output.mkdir()
    with ZipFile(output / PORTABLE, "x", compression=ZIP_DEFLATED) as archive:
        for name in sorted(portable):
            archive.write(source / name, name)
    portable_files(output / PORTABLE, portable)
    setup, uninstaller = build_installer(work, source, desktop, installed, env, args.sign)
    setup = setup.rename(output / SETUP)
    check_windows_version(setup, version)
    setup_files(args.seven_zip, installed, setup)
    if args.sign:
        authenticode(env, "Sign", setup)
        setup_files(args.seven_zip, installed, setup)
        for file in (source / ENGINE, source / APP, desktop, setup):
            authenticode(env, "Verify", file)
        portable_files(output / PORTABLE, portable)

    hashes = package_hashes(output)
    (output / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n", encoding="ascii")
    print(f"PASS Repacked and checked {len(portable)} files in each package")
    return {
        "version": version, "mode": "signed" if args.sign else "unsigned rehearsal",
        "targets": {"portable/" + APP: portable[APP], "installed/" + APP: installed[APP],
                    ENGINE: installed[ENGINE], "uninstall.exe": digest(uninstaller), SETUP: digest(setup)},
        "packages": hashes, "unsigned_inputs": package_hashes(DIST),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seven-zip", default="7z.exe")
    parser.add_argument("--runtime-references", nargs=2, type=Path, metavar=("PYTHON_ZIP", "WEBVIEW2_NUPKG"))
    parser.add_argument("--sign", action="store_true", help="use an approved current-user signing certificate")
    parser.add_argument("--sign-tool", type=Path)
    parser.add_argument("--thumbprint")
    parser.add_argument("--timestamp-url")
    args = parser.parse_args()
    folder = ROOT / "build/signing"
    folder.mkdir(exist_ok=True, parents=True)
    destination = folder / "signed"
    if args.sign:
        require(not destination.exists(), "Review and archive the previous signed candidate first")
    with TemporaryDirectory(dir=folder, prefix="stage-") as tmp:
        work = Path(tmp)
        report = prepare(work, args)
        if args.sign:
            (work / "candidate").rename(destination)
            print("Signed candidate staged in build/signing/signed. External distribution remains on hold.")
        else:
            print("Unsigned rehearsal only. No publisher, signature or timestamp was verified.")
        name = "signed.json" if args.sign else "rehearsal.json"
        (folder / name).write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
