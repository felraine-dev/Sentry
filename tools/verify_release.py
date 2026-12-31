"""Compare our trusted, unsigned Windows packages with their reviewed build inputs."""
import argparse
from hashlib import sha256
from io import BytesIO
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
from build_sidecar import VC_PREFIXES, VC_RUNTIME
from release_notices import EXTRA, LOADER, NATIVE, NOTICE, ROOT, SOURCES, digest, generate, read, require

DIST = ROOT / "dist"
SETUP = "Sentry-Setup-x64.exe"
PORTABLE = "Sentry-windows-x64.zip"
PLUGINS = {"nsDialogs.dll", "System.dll", "NSISdl.dll", "StartMenu.dll",
           "nsis_tauri_utils.dll", "modern-wizard.bmp"}
# Normalize checkout line endings before comparing the approved license text.
MIT_SHA256 = "d73fe510bff72a80ba509b2bedc8dcc1c1490c633bfa0feb3a4201917bccf67c"
# Python 3.14.7 embeddable x64 and Microsoft.Web.WebView2 1.0.3800.47.
# Review the upstream releases and notices before changing either reference.
PYTHON_ZIP = "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15"
WEBVIEW_NUPKG = "56c9f26bdd07916a2d1949fb58a5c7e434dfa1173577dca879206050c4e718db"
# Imported by the reviewed Windows build. Never resolve dependencies using the
# developer's PATH, which can hide an accidental dependency on build tools.
WINDOWS_DLLS = {name + ".dll" for name in (
    "advapi32 bcrypt bcryptprimitives comctl32 combase crypt32 dwmapi gdi32 imm32 "
    "iphlpapi kernel32 msimg32 ntdll ole32 oleaut32 propsys rpcrt4 shell32 shlwapi "
    "user32 userenv version ws2_32"
).split()}
API_CONTRACTS = {"api-ms-win-" + name + ".dll" for name in (
    "core-path-l1-1-0", "core-synch-l1-2-0", "core-winrt-error-l1-1-0"
)} | {"api-ms-win-crt-" + name + "-l1-1-0.dll" for name in (
    "conio convert environment filesystem heap locale math private process "
    "runtime stdio string time utility"
).split()}


def check_desktop_policy(config, native):
    """Flag changes to the reviewed WebView boundary before Windows packaging."""
    app = config["app"]
    windows = app.get("windows", [])
    require(config["build"].get("frontendDist") == "../dist" and len(windows) == 1
            and windows[0].get("url", "index.html") == "index.html"
            and not any(app.get(key) for key in ("withGlobalTauri", "with-global-tauri")),
            "Review desktop content origin and global APIs")
    # By default Tauri picks up capability files even without a config entry.
    # Platform overrides must also be reviewed before relying on the base JSON.
    require(not any((native / "capabilities").rglob("*"))
            and not any((native / name).exists() for name in
                        ("tauri.windows.conf.json", "tauri.windows.conf.json5", "Tauri.windows.toml")),
            "Review Tauri capabilities or Windows configuration overrides")
    security = app.get("security", {})
    require(isinstance(security, dict) and set(security) == {"csp"}
            and isinstance(security["csp"], str), "Review Tauri security settings")
    # Accept reordered directives and whitespace, never duplicate directives.
    directives = [" ".join(item.split()) for item in security["csp"].split(";") if item.strip()]
    expected = {
        "default-src 'none'", "script-src 'self'", "connect-src ipc: http://ipc.localhost",
        "style-src 'self'", "img-src 'self' data:", "font-src 'self'", "base-uri 'none'",
        "form-action 'none'", "object-src 'none'",
    }
    require(len(directives) == len(expected) and set(directives) == expected,
            "Review desktop Content Security Policy")
    print("PASS Local desktop content, reviewed CSP and Tauri capability configuration")


def check_version():
    project = tomllib.loads(read(ROOT / "pyproject.toml"))["project"]
    tauri = json.loads(read(NATIVE / "tauri.conf.json"))
    check_desktop_policy(tauri, NATIVE)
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
    require(project["license-files"] == ["LICENSE"] and
            sha256(license_text.encode()).hexdigest() == MIT_SHA256 and
            license_text.startswith("MIT License\n\n" + tauri["bundle"]["copyright"] + "\n"),
            "Sentry license and copyright do not match")
    scanner = read(ROOT / "src/sentry_inspector/__init__.py")
    require(f'__version__ = "{version}"' in scanner.splitlines(), "Review scanner version")
    print(f"PASS Sentry {version} and MIT metadata across manifests and lockfiles")
    return version


def check_windows_version(path, version, *, unsigned=False):
    # pefile is installed with the Windows PyInstaller build tools. Read resources
    # directly so verification never starts a packaged executable.
    import pefile
    numeric = (*map(int, version.split(".")), 0)
    with pefile.PE(str(path), fast_load=True) as image:
        if unsigned:
            certificate = image.OPTIONAL_HEADER.DATA_DIRECTORY[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_SECURITY"]]
            require(not certificate.Size and not certificate.VirtualAddress,
                    f"Expected an unsigned Sentry build input for {path.name}")
        image.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        fixed = image.VS_FIXEDFILEINFO[0]
        tables = [table.entries for group in image.FileInfo for entry in group
                  for table in getattr(entry, "StringTable", [])]
        for key in ("FileVersion", "ProductVersion"):
            ms, ls = getattr(fixed, key + "MS"), getattr(fixed, key + "LS")
            require((ms >> 16, ms & 65535, ls >> 16, ls & 65535) == numeric,
                    f"Wrong numeric {key} on {path.name}")
            require(tables and all(t.get(key.encode()) == version.encode() for t in tables),
                    f"Wrong displayed {key} on {path.name}")
        require(all(t.get(b"ProductName") == b"Sentry" for t in tables),
                f"Wrong product identity on {path.name}")
        copyright_line = read(ROOT / "LICENSE").splitlines()[2].encode()
        require(all(t.get(b"LegalCopyright") == copyright_line for t in tables),
                f"Wrong copyright attribution on {path.name}")


def check_imports(name, machine, imports, payload):
    # The NSIS launcher is x86. The actual application and runtime must be x64.
    require(machine == (0x14C if name == SETUP else 0x8664), f"Wrong Windows architecture for {name}")
    folder = "sentry-runtime/" if name.startswith("sentry-runtime/") else ""
    for module in imports:
        if module in WINDOWS_DLLS or module in API_CONTRACTS:
            continue
        require(name != SETUP and folder + module in payload and re.fullmatch(r"[\w.-]+\.dll", module),
                f"Review dependency {module} imported by {name}")


def check_native_dependencies(expected, app, engine):
    """Review regular and delay imports as data. Clean OS tests still cover API availability."""
    import pefile
    files = {SETUP: DIST / SETUP, "Sentry.exe": app, "sentry-engine.exe": engine / "sentry-engine.exe"}
    for name in expected:
        if name.endswith((".dll", ".pyd")):
            files[name] = engine / name if "/" in name else app.parent / name
    payload = {name.lower() for name in expected}
    for name, path in files.items():
        if name != SETUP:
            require(digest(path) == expected[name], f"Unexpected native file {name}")
        with pefile.PE(str(path), fast_load=True) as image:
            image.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                          pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
            imports = {entry.dll.decode("ascii").lower()
                       for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
                       for entry in getattr(image, table, [])}
            check_imports(name, image.FILE_HEADER.Machine, imports, payload)
    print(f"PASS Architecture and DLL import checks on {len(files)} Windows binaries")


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


def check_runtime(expected, notices, python):
    """Check the app-local runtime and the notices shared by both packages."""
    copies = set()
    for name, checksum in expected.items():
        filename = Path(name).name
        lower = filename.lower()
        require(lower != "ucrtbase.dll" and not lower.startswith(("api-ms-win-", "vc_redist.")),
                f"Unexpected system runtime or installer in {name}")
        if lower.startswith(VC_PREFIXES):
            require(lower in VC_RUNTIME and name == f"sentry-runtime/{filename}" and lower not in copies,
                    f"Unexpected Visual C++ runtime in {name}")
            require(checksum == digest(python / filename), f"Runtime differs from CPython in {name}")
            copies.add(lower)
    require(copies == VC_RUNTIME, "Missing Visual C++ runtime")
    license_text = read(python / "LICENSE.txt")
    require("Additional Conditions for this Windows binary build" in license_text
            and license_text in notices, "Missing CPython Windows license or runtime conditions")
    for name in ("webview2-LICENSE.txt", "webview2-NOTICE.txt"):
        document = read(EXTRA / name)
        require(document and document in notices, f"Missing {name} in package notices")


def reference_archive(path, checksum):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == checksum, f"Unrecognized reference archive {path.name}")
    return ZipFile(BytesIO(data))


def check_runtime_references(expected, notices, python_zip, webview_nupkg):
    """Compare package hashes and notices with pinned upstream archives offline."""
    with reference_archive(python_zip, PYTHON_ZIP) as archive:
        names = {name.casefold(): name for name in archive.namelist()}
        # CPython supplies the top-level native files. Grammar wheels live in subfolders.
        native = {path: checksum for path, checksum in expected.items()
                  if re.fullmatch(r"sentry-runtime/[^/]+\.(dll|pyd)", path, re.I)}
        require(native, "No native CPython files to compare")
        for path, checksum in native.items():
            name = names.get(Path(path).name.casefold())
            require(name and sha256(archive.read(name)).hexdigest() == checksum,
                    f"CPython archive mismatch for {path}")
        license_text = archive.read("LICENSE.txt").decode("utf-8-sig").replace("\r\n", "\n").strip()
        require(license_text in notices, "CPython archive license mismatch")
    with reference_archive(webview_nupkg, WEBVIEW_NUPKG) as archive:
        loader = archive.read("runtimes/win-x64/native/WebView2Loader.dll")
        require(sha256(loader).hexdigest() == expected.get("WebView2Loader.dll"),
                "WebView2 SDK loader mismatch")
        for name in ("LICENSE.txt", "NOTICE.txt"):
            lines = archive.read(name).decode("utf-8-sig").splitlines()
            require("\n".join(line.rstrip() for line in lines).strip() in notices,
                    f"WebView2 SDK {name} mismatch")
    print(f"PASS {len(native)} native CPython files, WebView2 loader and upstream notices")


def check_installer_script(script):
    lines = {line.strip() for line in script.splitlines()}
    require('SetCompressor /SOLID "zlib"' in lines, "Review NSIS compression terms")
    require('!define INSTALLMODE "currentUser"' in lines, "Review installer scope")
    require('!define INSTALLWEBVIEW2MODE "downloadBootstrapper"' in lines
            and '!define WEBVIEW2BOOTSTRAPPERPATH ""' in lines
            and '!define WEBVIEW2INSTALLERPATH ""' in lines, "Review WebView2 deployment terms")


def setup_files(seven, expected, installer):
    installer = str(installer)
    listing = subprocess.check_output([seven, "l", "-ba", "-slt", installer], text=True)
    names = [name.replace("\\", "/") for name in re.findall("^Path = (.+)$", listing, re.M)]
    check_names(names, set(expected) | {"$PLUGINSDIR/" + name for name in PLUGINS})
    check_installer_script(read(NATIVE / "target/release/nsis/x64/installer.nsi"))
    with TemporaryDirectory(dir=ROOT / "build", prefix="release-check-") as tmp:
        subprocess.run([seven, "x", installer, "-o" + tmp], stdout=subprocess.DEVNULL, check=True)
        for name, checksum in expected.items():
            require(digest(Path(tmp) / name) == checksum, f"NSIS mismatch for {name}")
        for name in PLUGINS - {"modern-wizard.bmp"}:
            base = "NSIS-plugins/nsis_tauri_utils-0.6.1" if name == "nsis_tauri_utils.dll" else "NSIS-3.13"
            plugin = NATIVE / "target/.tauri" / base / "Plugins/x86-unicode" / name
            require(digest(Path(tmp) / "$PLUGINSDIR" / name) == digest(plugin), f"NSIS plugin mismatch for {name}")


def installer_binary(binary):
    # Tauri stamps NSIS into the unbundled executable while constructing the installer.
    marker = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
    require(binary.count(marker) == 1, "Expected one Tauri bundle type marker")
    return binary.replace(marker, marker[:-3] + b"NSS")


def package_hashes(directory):
    return [f"{digest(directory / name)}  {name}" for name in (SETUP, PORTABLE)]


def verify_unsigned(seven, references=None):
    """Return both verified payload inventories for isolated signing preparation."""
    version = check_version()
    target = subprocess.check_output(["rustc", "-vV"], text=True).split("host: ")[1].splitlines()[0]
    generate(target)
    require(read(DIST / "SHA256SUMS.txt").splitlines() == package_hashes(DIST),
            "Recheck release SHA-256 manifest")
    app = NATIVE / "target/release/sentry-desktop.exe"
    for path in (app, DIST / SETUP, DIST / "sentry-engine/sentry-engine.exe",
                 DIST / "sentry-engine-x86_64-pc-windows-msvc.exe"):
        check_windows_version(path, version, unsigned=True)
    print(f"PASS Unsigned Windows inputs, version {version} and copyright on all four Sentry executables")
    expected = {
        "Sentry.exe": digest(app),
        "LICENSE.txt": digest(ROOT / "LICENSE"),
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
    check_native_dependencies(expected, app, engine)
    notices = read(ROOT / "build/release" / NOTICE)
    check_runtime(expected, notices, Path(sys.base_prefix))
    print("PASS Visual C++ files from CPython, Windows license and WebView2 notices")
    if references:
        check_runtime_references(expected, notices, *references)
    else:
        print("Upstream archive comparison skipped. Supply --runtime-references to include it.")
    portable_files(DIST / PORTABLE, expected)
    print(f"PASS Portable ZIP contains exactly {len(expected)} verified files")
    installed = {**expected, "Sentry.exe": sha256(installer_binary(app.read_bytes())).hexdigest()}
    setup_files(seven, installed, DIST / SETUP)
    print("PASS Installer files, NSIS plugins, release checksums, notices and MPL sources")
    print("Private package checks only. Confirm redistribution rights separately in RELEASING.md.")
    return version, expected, installed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seven-zip", default="7z.exe")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--metadata-only", action="store_true", help="check release inputs before compiling")
    mode.add_argument("--runtime-references", nargs=2, type=Path, metavar=("PYTHON_ZIP", "WEBVIEW2_NUPKG"),
                      help="compare the GNU build with local copies of the reviewed upstream archives")
    args = parser.parse_args()
    if args.metadata_only:
        check_version()
    else:
        verify_unsigned(args.seven_zip, args.runtime_references)


if __name__ == "__main__":
    main()
