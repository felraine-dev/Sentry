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
    project = tomllib.loads(read(ROOT / "pyproject.toml"))["project"]
    tauri = json.loads(read(NATIVE / "tauri.conf.json"))
    cargo = tomllib.loads(read(NATIVE / "Cargo.toml"))["package"]
    frontend = json.loads(read(ROOT / "desktop/package.json"))
    npm_lock = json.loads(read(ROOT / "desktop/package-lock.json"))
    crates = tomllib.loads(read(NATIVE / "Cargo.lock"))["package"]
    local = [p for p in crates if p["name"] == cargo["name"] and "source" not in p]
    require(len(local) == 1, "Expected one Sentry package in Cargo.lock")
    version = project["version"]
    require(re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", version)
            and max(map(int, version.split("."))) <= 65535, "Expected a numeric Windows release version")
    for item in (tauri, cargo, frontend, npm_lock, npm_lock["packages"][""], local[0]):
        require(version == item["version"], "Inconsistent Sentry versions in manifests or lockfiles")
    for item in (project, tauri["bundle"], cargo, frontend, npm_lock["packages"][""]):
        require(item["license"] == "MIT", "Review Sentry license metadata")
    require(frontend["private"] is True and cargo["publish"] is False, "Review package publication flags")
    license_text = read(ROOT / "LICENSE")
    require(license_text.startswith("MIT License\n\n" + tauri["bundle"]["copyright"] + "\n"),
            "Sentry license and copyright do not match")
    scanner = read(ROOT / "src/sentry_inspector/__init__.py")
    require(f'__version__ = "{version}"' in scanner.splitlines(), "Review scanner version")
    print(f"PASS Sentry {version} and MIT metadata across manifests and lockfiles")
    return version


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
