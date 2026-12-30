"""Compare our trusted, unsigned Windows packages with their reviewed build inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile

# -I omits the script directory. Import only from this trusted checkout.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_notices import LOADER, NATIVE, NOTICE, ROOT, SOURCES, digest, generate, read, require

DIST = ROOT / "dist"
SETUP = "Sentry-Setup-x64.exe"
PORTABLE = "Sentry-windows-x64.zip"
PLUGINS = {"nsDialogs.dll", "System.dll", "NSISdl.dll", "StartMenu.dll",
           "nsis_tauri_utils.dll", "modern-wizard.bmp"}


def check_version():
    version = json.loads(read(NATIVE / "tauri.conf.json"))["version"]
    for actual in (
        tomllib.loads(read(NATIVE / "Cargo.toml"))["package"]["version"],
        json.loads(read(ROOT / "desktop/package.json"))["version"],
        tomllib.loads(read(ROOT / "pyproject.toml"))["project"]["version"],
    ):
        require(version == actual, "Inconsistent Sentry versions in package manifests")
    require(f"Sentry Desktop · v{version}</small>" in read(ROOT / "desktop/src/main.tsx"),
            "Review desktop version label")
    print(f"PASS Sentry {version} in desktop, Rust, Tauri and Python manifests")


def check_names(names, expected):
    require(len(names) == len(set(names)), "Duplicate package path")
    unexpected = set(names) ^ set(expected)
    require(not unexpected, f"Unexpected or missing package files: {sorted(unexpected)}")


def portable_files(path, expected):
    with ZipFile(path) as archive:
        names = [item.filename for item in archive.infolist() if not item.is_dir()]
        check_names(names, expected)
        for name, checksum in expected.items():
            require(sha256(archive.read(name)).hexdigest() == checksum, f"Portable ZIP mismatch for {name}")


def setup_files(seven, expected):
    installer = str(DIST / SETUP)
    listing = subprocess.check_output([seven, "l", "-ba", "-slt", installer], text=True)
    names = [name.replace("\\", "/") for name in re.findall("^Path = (.+)$", listing, re.M)]
    check_names(names, set(expected) | {"$PLUGINSDIR/" + name for name in PLUGINS})
    nsis = NATIVE / "target/release/nsis/x64/installer.nsi"
    require('SetCompressor /SOLID "zlib"' in read(nsis), "Review NSIS compression terms")
    require('!define INSTALLMODE "currentUser"' in read(nsis), "Review installer scope")
    with TemporaryDirectory(dir=ROOT / "build", prefix="release-check-") as tmp:
        subprocess.run([seven, "x", installer, "-o" + tmp], stdout=subprocess.DEVNULL, check=True)
        for name, checksum in expected.items():
            require(digest(Path(tmp) / name) == checksum, f"NSIS mismatch for {name}")
        for name in PLUGINS - {"modern-wizard.bmp"}:
            base = "NSIS-plugins/nsis_tauri_utils-0.6.1" if name == "nsis_tauri_utils.dll" else "NSIS-3.13"
            plugin = NATIVE / "target/.tauri" / base / "Plugins/x86-unicode" / name
            require(digest(Path(tmp) / "$PLUGINSDIR" / name) == digest(plugin), f"NSIS plugin mismatch for {name}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seven-zip", default="7z.exe")
    args = parser.parse_args()
    check_version()
    target = subprocess.check_output(["rustc", "-vV"], text=True).split("host: ")[1].splitlines()[0]
    generate(target)
    hashes = [f"{digest(DIST / name)}  {name}" for name in (SETUP, PORTABLE)]
    require(read(DIST / "SHA256SUMS.txt").splitlines() == hashes, "Recheck release SHA-256 manifest")
    app = NATIVE / "target/release/sentry-desktop.exe"
    expected = {
        "Sentry.exe": digest(app),
        "Inter-LICENSE.txt": digest(ROOT / "desktop/node_modules/@fontsource-variable/inter/LICENSE"),
        "sentry-engine.exe": digest(DIST / "sentry-engine/sentry-engine.exe"),
        NOTICE: digest(ROOT / "build/release" / NOTICE),
        SOURCES: digest(ROOT / "build/release" / SOURCES),
    }
    if target.endswith("-gnu"):
        expected["WebView2Loader.dll"] = LOADER
    engine = DIST / "sentry-engine"
    for file in (engine / "sentry-runtime").rglob("*"):
        if file.is_file():
            expected[file.relative_to(engine).as_posix()] = digest(file)
    portable_files(DIST / PORTABLE, expected)
    print(f"PASS Portable ZIP contains exactly {len(expected)} verified files")
    # Tauri stamps NSIS into the unbundled executable while constructing the installer.
    binary = app.read_bytes()
    marker = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
    require(binary.count(marker) == 1, "Expected one Tauri bundle type marker")
    expected["Sentry.exe"] = sha256(binary.replace(marker, marker[:-3] + b"NSS")).hexdigest()
    setup_files(args.seven_zip, expected)
    print("PASS Installer files, NSIS plugins, release checksums, notices and MPL sources")
    print("Private package checks only. Review publication requirements in RELEASING.md.")


if __name__ == "__main__":
    main()
