"""Generate the Windows notices offline, using only trusted local build inputs."""
import argparse
import ast
from hashlib import sha256
from html.parser import HTMLParser
from importlib.metadata import distribution
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tomllib
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "desktop/src-tauri"
EXTRA = ROOT / "release/licenses"
NOTICE = "THIRD-PARTY-NOTICES.txt"
SOURCES = "THIRD-PARTY-SOURCES.zip"
LOADER = "86545b66cdb0603bc26b626fb9ad610cb6e71f28d468f5ea66df23b03dda96d5"
REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
LEGAL = re.compile(r"^(licen[sc]e|copying|copyright|notice|unlicense|authors)(?:$|[._-])", re.I)
SUPPLEMENTS = {
    "alloc-stdlib-0.3.0": "alloc-stdlib.txt",
    "webview2-com-0.39.1": "webview2-rs.txt",
    "webview2-com-sys-0.39.1": "webview2-rs.txt",
    "webview2-com-macros-0.8.1": "webview2-rs.txt",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return path.read_text(encoding="utf-8-sig").strip()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


class Catalog:
    def __init__(self):
        self.texts = {}
        self.sources = {}
        self.review = {}

    def add(self, component, documents):
        require(documents, f"No license text for {component}")
        for doc in documents:
            require(doc.strip(), f"Empty license for {component}")
            self.texts.setdefault(doc.strip(), set()).add(component)

    def render(self):
        intro = (
            "Sentry | Third-party notices\n\n"
            "These terms apply to their respective components. They do not license Sentry itself.\n"
            "The inventory includes build dependencies and optional components conservatively.\n"
            "Where upstream offers alternatives, the original choices are preserved.\n\n"
            "Source for the unmodified Mozilla Public License 2.0 components is in the adjacent\n"
            f"{SOURCES}. Each .crate is a gzip-compressed tar archive, under MPL 2.0.\n"
            "See https://www.mozilla.org/MPL/2.0/ and the license text below.\n"
            "Keep these files with the application when redistributing it.\n"
        )
        require(self.sources, "Review changed MPL source inventory")
        for name, archive in sorted(self.sources.items()):
            intro += f"\n{name}  SHA-256 {digest(archive)}"
        blocks = ["\n".join(sorted(labels)) + "\n\n" + doc for doc, labels in self.texts.items()]
        text = "\n\n".join([intro] + sorted(blocks)) + "\n"
        require(str(ROOT).lower() not in text.lower(), "Local project path in notice")
        return text

    def write(self, destination, text):
        with ZipFile(destination / SOURCES, "w") as z:
            for name, archive in sorted(self.sources.items()):
                z.writestr(ZipInfo(name), archive.read_bytes())
        (destination / NOTICE).write_text(text, encoding="utf-8", newline="\n")


def cargo_packages(book, target):
    metadata = json.loads(subprocess.check_output([
        "cargo", "metadata", "--offline", "--locked", "--format-version", "1",
        "--filter-platform", target, "--manifest-path", str(NATIVE / "Cargo.toml")
    ]))
    lock = tomllib.loads(read(NATIVE / "Cargo.lock"))
    checksums = {(p["name"], p["version"]): p.get("checksum") for p in lock["package"]}
    packages = [p for p in metadata["packages"] if p["id"] != metadata["resolve"]["root"]]
    packages.sort(key=lambda p: (p["name"], p["version"]))
    mpl = next(p for p in packages if p["name"] == "cssparser")
    mpl_text = read(Path(mpl["manifest_path"]).parent / "LICENSE")
    require("Mozilla Public License Version 2.0" in mpl_text, "Missing MPL text")
    for pkg in packages:
        name, version, license_id = pkg["name"], pkg["version"], pkg["license"]
        key = f"{name}-{version}"
        require(pkg["source"] == REGISTRY and license_id, f"Review source and license for {key}")
        base = Path(pkg["manifest_path"]).parent
        archive = base.parents[2] / "cache" / base.parent.name / (key + ".crate")
        require(digest(archive) == checksums[name, version], f"Cargo checksum mismatch for {key}")
        documents = [read(f) for f in sorted(base.iterdir()) if f.is_file() and LEGAL.match(f.name)]
        if key in SUPPLEMENTS:
            documents.append(read(EXTRA / SUPPLEMENTS[key]))
        if name == "regex-syntax":
            documents.append(read(base / "src/unicode_tables/LICENSE-UNICODE"))
        if name == "libsqlite3-sys":
            header = read(base / "sqlite3/sqlite3.h")
            sqlite = re.search(r'#define SQLITE_VERSION\s+"([\d.]+)"', header)[1]
            book.add(f"SQLite {sqlite} (bundled)", ["Public domain. https://sqlite.org/copyright.html"])
        if license_id == "MPL-2.0":
            # Ship the exact lockfile archive and check that its source wasn't patched locally.
            with tarfile.open(archive, "r:gz") as tar:
                for member in tar:
                    if member.isfile():
                        local = base / Path(member.name).relative_to(key)
                        require(tar.extractfile(member).read() == local.read_bytes(), f"Edited source in {key}")
            book.sources[archive.name] = archive
            if not documents:
                documents.append(mpl_text)
        if name == "webview2-com-sys":
            require(digest(base / "x64/WebView2Loader.dll") == LOADER, "Review the WebView2 SDK version")
        book.add(f"Rust | {name} {version} | {license_id}", documents)
    print(f"Verified {len(packages)} locked Cargo archives including build dependencies")


def frontend(book):
    base = ROOT / "desktop"
    lock = json.loads(read(base / "package-lock.json"))
    for key, pkg in sorted(lock["packages"].items()):
        if not key or (pkg.get("dev") and key not in {"node_modules/tailwindcss", "node_modules/vite"}):
            continue
        folder = base / key
        data = json.loads(read(folder / "package.json"))
        require(data["version"] == pkg["version"], f"Run npm ci for {key}")
        documents = [read(f) for f in sorted(folder.iterdir()) if f.is_file() and LEGAL.match(f.name)]
        if data["name"] == "vite":
            # Include the MIT notice for the injected modulepreload helper.
            documents = [documents[0].split("# Licenses of bundled dependencies")[0]]
        book.add(f"UI | {data['name']} {data['version']} | {pkg['license']}", documents)


def scanner(book):
    # PyInstaller creates these tables in the trusted checkout. Do not import frozen code.
    work = ROOT / "build/sidecar/work/sidecars"
    modules = ast.literal_eval(read(work / "PYZ-00.toc"))[1]
    packages = {name.split(".")[0] for name, path, _ in modules if "site-packages" in Path(path).parts}
    require("packaging" in packages and "tree_sitter" in packages, "Missing sidecar inventory")
    for package in sorted(packages | {"pyinstaller"}):
        dist = distribution(package)
        documents = [read(dist.locate_file(f)) for f in dist.files
                     if ".dist-info/" in f.as_posix() and LEGAL.match(f.name)]
        book.add(f"Python | {dist.name} {dist.version}", documents)
        book.review[dist.name] = dist.version
    python = ".".join(map(str, sys.version_info[:3]))
    book.review["CPython"] = python
    book.add(f"CPython {python} for Windows and incorporated software",
             [read(Path(sys.base_prefix) / "LICENSE.txt"), read(EXTRA / "cpython-3.14.7.txt")])
    runtime = ROOT / "dist/sentry-engine/sentry-runtime"
    expected = {}
    for name, source, kind in ast.literal_eval(read(work / "COLLECT-00.toc"))[0]:
        if kind == "EXECUTABLE":
            continue
        path = runtime / name
        require(digest(path) == digest(Path(source)), f"Changed frozen input {name}")
        expected[path.relative_to(runtime).as_posix()] = digest(path)
    actual = {p.relative_to(runtime).as_posix() for p in runtime.rglob("*") if p.is_file()}
    require(actual == expected.keys(), "Unexpected file in the staged runtime")
    # The library zip can vary with timestamps. The native DLLs and grammars must match exactly.
    book.review["runtime"] = {k: v for k, v in expected.items() if k != "base_library.zip"}
    require(digest(ROOT / "dist/sentry-engine/sentry-engine.exe") == digest(work / "sentry-engine.exe"),
            "Rebuild the scanner before generating notices")


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "li", "td", "tr", "pre"}:
            self.parts.append("\n")


def platform_notices(book, target):
    rust = subprocess.check_output(["rustc", "--version"], text=True).strip()
    book.review["rustc"] = rust
    root = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip())
    docs = root / "share/doc/rust"
    page = PlainText()
    page.feed(read(docs / "COPYRIGHT-library.html"))
    page.close()
    book.add(f"Rust standard library | {rust}",
             ["".join(page.parts), read(docs / "licenses/MIT.txt"), read(docs / "licenses/Apache-2.0.txt")])
    if target.endswith("-gnu"):
        book.review["gcc"] = subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip()
        book.add("MinGW-w64 runtime 14.0.0", [read(EXTRA / "mingw-w64.txt")])
        book.add("GCC 16.2.0 runtime with GCC Runtime Library Exception",
                 [read(EXTRA / "gcc-exception.txt"), read(EXTRA / "gcc-gpl.txt")])
    book.add("Microsoft.Web.WebView2 1.0.3800.47 | SDK loader only",
             [read(EXTRA / "webview2-LICENSE.txt"), read(EXTRA / "webview2-NOTICE.txt")])
    book.add("OpenSSL 3.5.7", [read(EXTRA / "openssl-3.5.7.txt")])
    book.add("XZ 5.2.5 | liblzma only", [read(EXTRA / "xz.txt")])
    book.add("zlib-ng 2.2.4", [read(EXTRA / "zlib-ng.txt")])
    book.add("Installer only | NSIS 3.13 with zlib, Modern UI 2, NSISdl and nsis_tauri_utils 0.6.1",
             [read(EXTRA / "nsis.txt")])


def check_review(inventory, reviewed, development):
    if reviewed.is_file() and json.loads(read(reviewed)) == inventory:
        return ""
    reason = f"Review build/release/inventory.json against release/{reviewed.name} before redistribution"
    require(development, reason)
    print("WARNING", reason)
    return "UNREVIEWED DEVELOPMENT BUILD. Dependency versions or notices may differ. Do not distribute.\n\n"


def generate(target, development=False):
    book = Catalog()
    for path in [NATIVE / "Cargo.lock", ROOT / "desktop/package-lock.json"]:
        book.review[path.name] = sha256(read(path).encode()).hexdigest()
    book.review["target"] = target
    scanner(book)
    frontend(book)
    cargo_packages(book, target)
    platform_notices(book, target)
    output = ROOT / "build/release"
    output.mkdir(exist_ok=True, parents=True)
    text = book.render()
    book.review["notices_sha256"] = sha256(text.encode()).hexdigest()
    (output / "candidate.txt").write_text(text, encoding="utf-8", newline="\n")
    # Never auto-approve changes. Leave the candidate inventory for a human diff.
    (output / "inventory.json").write_text(json.dumps(book.review, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8")
    warning = check_review(book.review, ROOT / "release" / f"{target}.json", development)
    book.write(output, warning + text)
    print(f"Generated {len(book.texts)} distinct notice texts and {len(book.sources)} MPL source archives")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=["x86_64-pc-windows-gnu", "x86_64-pc-windows-msvc"])
    parser.add_argument("--development", action="store_true", help="mark unknown builds as non-distributable")
    args = parser.parse_args()
    generate(args.target, args.development)
