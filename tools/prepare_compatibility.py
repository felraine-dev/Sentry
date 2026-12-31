"""Create a private test kit from the verified local Windows packages. Never publish it."""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_release import (DIST, NOTICE, PORTABLE, ROOT, SETUP, digest, package_hashes, portable_files,
                            read, require, setup_files, verify_unsigned)

RUNNER = "test_windows.ps1"
# The owner approved an unsigned first beta only. Future versions require
# signed evidence unless the release policy is explicitly reviewed again.
UNSIGNED_BETA_VERSION = "0.2.0"
MATRIX = {(os_name, layout) for os_name in ("Windows10", "Windows11")
          for layout in ("portable", "installed")}


def check_bundled_sqlite(notices):
    """Check the SQLite version from the verified Windows notice inventory."""
    # The notice generator reads sqlite3.h from the Windows Cargo dependency.
    # RUSTSEC-2026-0459 applies to our bundled build, not a system DLL.
    entries = re.findall(r"^SQLite (.+) \(bundled\)$", notices, re.M)
    if len(entries) != 1 or not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){2,3}", entries[0]):
        print("HOLD Review the bundled SQLite version in the verified notices.")
        return False
    version = entries[0]
    if tuple(map(int, version.split("."))) < (3, 54, 0):
        print(f"HOLD Bundled SQLite {version} requires an update for RUSTSEC-2026-0459 (3.54.0 or later).")
        return False
    print(f"PASS Bundled SQLite {version} meets the RUSTSEC-2026-0459 version requirement.")
    return True


def unique_fields(pairs):
    # JSON's usual last-value-wins behavior could conceal a failed status.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate Windows test report field")
    return fields


def check_results(kit, manifest, checksum):
    """Review matching reports as evidence. No test record authorizes publication."""
    passed, failed = set(), set()
    development = invalid = 0
    for path in sorted(kit.glob("result-*.json")):
        try:
            if path.stat().st_size > 16384:
                raise ValueError
            run = json.loads(read(path), object_pairs_hook=unique_fields)
            key = run["target"], run["package"]
            build = run["build"]
            if (key not in MATRIX or type(build) is not int or type(run["schema"]) is not int or
                    not (build == 19045 if key[0] == "Windows10" else build >= 22000) or
                    run["manifest"].lower() != checksum or run["signed"] is not manifest["signed"] or
                    any(run[k] != manifest[k] for k in ("schema", "version", "zip", "setup")) or
                    run["environment"] not in ("Development", "Disposable") or
                    run["status"] not in ("passed", "failed")):
                raise ValueError
            if run["status"] == "passed" and (
                    run["stage"] != "complete" or not re.fullmatch(r"\d+(\.\d+){3}", run["webview2"])
                    or not any(map(int, run["webview2"].split(".")))):
                raise ValueError
            if run["environment"] == "Development":
                development += 1
            elif run["status"] == "failed":
                failed.add(key)
            else:
                passed.add(key)
        except (OSError, KeyError, TypeError, AttributeError, ValueError, RecursionError):
            invalid += 1
    print(f"Development reports excluded from disposable coverage: {development}")
    print(f"Invalid or mismatched reports requiring review: {invalid}")
    for key in sorted(MATRIX):
        status = "failure recorded" if key in failed else "passed" if key in passed else "missing"
        print(f"{key[0]} {key[1]}: {status}")
    if manifest["signed"] is True:
        candidate = "Signed candidate"
    elif manifest["signed"] is False and manifest["version"] == UNSIGNED_BETA_VERSION:
        candidate = f"Unsigned first beta {UNSIGNED_BETA_VERSION}"
    else:
        print(f"HOLD Only the {UNSIGNED_BETA_VERSION} first beta permits unsigned coverage.")
        return False
    print(candidate)
    if failed or invalid or passed != MATRIX:
        print("HOLD Disposable Windows smoke test coverage is incomplete or requires review.")
        return False
    print("PASS Both Windows versions and layouts have matching smoke reports.")
    print("Still review image provenance, interactive tests, redistribution rights and publication approval.")
    return True


def signed_payload(folder, version, portable, installed):
    report = json.loads(read(folder.parent / "signed.json"))
    require(report["mode"] == "signed" and report["version"] == version
            and report["unsigned_inputs"] == package_hashes(DIST)
            and report["packages"] == package_hashes(folder),
            "Signed candidate or unsigned inputs changed")
    targets = report["targets"]
    require(targets[SETUP] == digest(folder / SETUP), "Signed installer mismatch")
    # Every non-executable must continue to match the reviewed unsigned inventory.
    for files, variant in ((portable, "portable"), (installed, "installed")):
        files["Sentry.exe"] = targets[variant + "/Sentry.exe"]
        files["sentry-engine.exe"] = targets["sentry-engine.exe"]
    return targets["uninstall.exe"]


def check_beta_notes(manifest, notes):
    """Keep the unsigned disclosure and both published hashes tied to this candidate."""
    require(re.search(r"\bunsigned\b", notes.split("\n## ", 1)[0], re.I),
            "Disclose the unsigned beta at the top of RELEASE_NOTES.md")
    for name, key in ((SETUP, "setup"), (PORTABLE, "zip")):
        rows = re.findall(rf"^\|[ \t]*`?{re.escape(name)}`?[ \t]*\|[ \t]*`?([0-9a-fA-F]{{64}})`?[ \t]*\|",
                          notes, re.M)
        require([value.lower() for value in rows] == [manifest[key]],
                f"Update the {name} checksum in RELEASE_NOTES.md")


def build_kit(seven, signed, check=False):
    version, portable, installed = verify_unsigned(seven)
    source = ROOT / "build/signing/signed" if signed else DIST
    uninstaller = signed_payload(source, version, portable, installed) if signed else None
    checksums = package_hashes(source)
    require(read(source / "SHA256SUMS.txt").splitlines() == checksums, "Unexpected checksum manifest")
    output = ROOT / "build/compatibility"
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output, prefix="prepare-") as tmp:
        kit = Path(tmp) / "kit"
        kit.mkdir()
        for name in [SETUP, PORTABLE]:
            shutil.copyfile(source / name, kit / name)
        require(package_hashes(kit) == checksums, "Candidate changed while copying")
        portable_files(kit / PORTABLE, portable)
        setup_files(seven, installed, kit / SETUP)
        shutil.copyfile(ROOT / "tools" / RUNNER, kit / RUNNER)
        shutil.copyfile(ROOT / "release/WINDOWS-TESTING.md", kit / "README.md")
        manifest = {
            "schema": 1, "version": version, "signed": signed, "runner": digest(kit / RUNNER),
            "setup": digest(kit / SETUP), "zip": digest(kit / PORTABLE),
            "portable": portable, "installed": installed, "uninstaller": uninstaller,
        }
        path = kit / "manifest.json"
        path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf8")
        checksum = digest(path)
        destination = output / f"{version}-{checksum[:12]}"
        if destination.exists():
            require(all(digest(destination / item.name) == digest(item) for item in kit.iterdir()),
                    "Existing test kit differs. Review it before creating a replacement.")
        else:
            kit.rename(destination)
        print(f"Private compatibility kit in {destination}")
        print(f"Runner SHA256 {manifest['runner']}")
        print(f"Manifest SHA256 {checksum}")
        if check:
            if not signed and version == UNSIGNED_BETA_VERSION:
                check_beta_notes(manifest, read(ROOT / "RELEASE_NOTES.md"))
                print("PASS Unsigned beta disclosure and both release note checksums")
            # Show both decisions so a security hold never hides missing OS tests.
            sqlite_ok = check_bundled_sqlite(read(ROOT / "build/release" / NOTICE))
            windows_ok = check_results(destination, manifest, checksum)
            return sqlite_ok and windows_ok
        print("Keep the hashes independently. Kit preparation does not test an OS.")
        return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seven-zip", default="7z.exe")
    parser.add_argument("--signed", action="store_true",
                        help="use the separate signed candidate instead of the unsigned build")
    parser.add_argument("--check-results", action="store_true",
                        help=f"check bundled SQLite and both layouts on both clean OS targets. Only {UNSIGNED_BETA_VERSION} may be unsigned")
    args = parser.parse_args()
    if not build_kit(args.seven_zip, args.signed, args.check_results):
        sys.exit(1)
