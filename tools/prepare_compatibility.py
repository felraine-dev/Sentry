"""Create a private test kit from the verified local Windows packages. Never publish it."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_release import (DIST, PORTABLE, ROOT, SETUP, digest, package_hashes, portable_files,
                            read, require, setup_files, verify_unsigned)

RUNNER = "test_windows.ps1"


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


def build_kit(seven, signed):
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
        print("Keep the hashes independently. No clean-machine result has been recorded.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seven-zip", default="7z.exe")
    parser.add_argument("--signed", action="store_true", help="use the separate signed candidate")
    args = parser.parse_args()
    build_kit(args.seven_zip, args.signed)
