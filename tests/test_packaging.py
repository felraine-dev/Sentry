"""Offline regression checks for the Windows packaging tools."""
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
runtime_binaries = run_path(str(TOOLS / "build_sidecar.py"))["runtime_binaries"]
notices = run_path(str(TOOLS / "release_notices.py"))


@pytest.mark.parametrize("change", [
    "remote_window", "global_api", "remote_assets", "extra_window", "weaker_csp",
    "duplicate_directive", "missing_csp", "inline_permissions", "capability_file", "override",
])
def test_desktop_security_changes_require_review(tmp_path, monkeypatch, change):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    config = json.loads(release.read(release.NATIVE / "tauri.conf.json"))
    app = config["app"]
    security = app["security"]
    security["csp"] = ";\n  ".join(reversed(security["csp"].split(";"))) + ";"
    release.check_desktop_policy(config, tmp_path)
    if change == "remote_window":
        app["windows"][0]["url"] = "https://example.invalid"
    elif change == "global_api":
        app["withGlobalTauri"] = True
    elif change == "remote_assets":
        config["build"]["frontendDist"] = "https://example.invalid"
    elif change == "extra_window":
        app["windows"].append({"label": "extra"})
    elif change == "weaker_csp":
        security["csp"] = security["csp"].replace("script-src 'self'", "script-src *")
    elif change == "duplicate_directive":
        security["csp"] += "script-src 'self'"
    elif change == "missing_csp":
        del security["csp"]
    elif change == "inline_permissions":
        security["capabilities"] = ["extra"]
    elif change == "capability_file":
        (tmp_path / "capabilities").mkdir()
        (tmp_path / "capabilities/test.json").write_text("{}")
    elif change == "override":
        (tmp_path / "tauri.windows.conf.json").write_text("{}")
    with pytest.raises(ValueError, match="Review"):
        release.check_desktop_policy(config, tmp_path)


def test_native_sources(tmp_path):
    python = tmp_path / "Python"
    packages = tmp_path / "packages"
    entries = []
    for file in (python / "python314.dll", python / "DLLs" / "_ssl.pyd",
                 packages / "tree_sitter_python" / "_binding.pyd"):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
        entries.append((file.name, str(file), "BINARY"))
    system = [(name, "unrelated", "BINARY") for name in
              ("ucrtbase.dll", "API-MS-WIN-core-file.dll", "api-ms-win-crt-time.dll")]
    assert list(runtime_binaries(entries + system, python, packages)) == entries


@pytest.mark.parametrize("source", ["elsewhere/VCRUNTIME140.dll", "other/_binding.pyd",
                                    "tree_sitter_python/unexpected.dll"])
def test_reject_unreviewed_binary(tmp_path, source):
    file = tmp_path / source
    file.parent.mkdir()
    file.touch()
    with pytest.raises(ValueError, match="Unreviewed"):
        list(runtime_binaries([(file.name, str(file), "BINARY")], tmp_path / "Python", tmp_path))


def test_vc_runtime_requires_original_names_and_python_root(tmp_path):
    python = tmp_path / "Python"
    (python / "DLLs").mkdir(parents=True)
    names = ("VCRUNTIME140.dll", "VCRUNTIME140_1.dll")
    entries = []
    for name in names:
        (python / name).touch()
        entries.append((name, str(python / name), "BINARY"))
    assert list(runtime_binaries(entries, python, tmp_path)) == entries
    for dest, src in [
        ("VCRUNTIME140D.dll", "VCRUNTIME140D.dll"),
        ("msvcp140.dll", "msvcp140.dll"),
        (names[0], "DLLs/" + names[0]),
        (names[0], names[1]),
        ("renamed.dll", names[0]),
        ("nested/" + names[0], names[0]),
    ]:
        (python / src).touch()
        with pytest.raises(ValueError, match="Unreviewed native"):
            list(runtime_binaries([(dest, str(python / src), "BINARY")], python, tmp_path))


def test_runtime_checks_require_original_dlls_and_complete_notices(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    files = {}
    for name in ("VCRUNTIME140.dll", "VCRUNTIME140_1.dll"):
        (tmp_path / name).write_bytes(name.encode())
        files["sentry-runtime/" + name] = release.digest(tmp_path / name)
    license_text = "Additional Conditions for this Windows binary build\nsynthetic conditions"
    (tmp_path / "LICENSE.txt").write_text(license_text, encoding="utf8")
    docs = [license_text, release.read(release.EXTRA / "webview2-LICENSE.txt"),
            release.read(release.EXTRA / "webview2-NOTICE.txt")]
    text = "\n\n".join(docs)
    release.check_runtime(files, text, tmp_path)
    for doc in docs:
        with pytest.raises(ValueError, match="Missing"):
            release.check_runtime(files, text.replace(doc, doc[:-1]), tmp_path)
    with pytest.raises(ValueError, match="Missing Visual"):
        release.check_runtime({}, text, tmp_path)
    for name in ("ucrtbase.dll", "API-MS-WIN-crt-time.dll", "vc_redist.x64.exe", "msvcp140.dll",
                 "sentry-runtime/vcruntime140.dll", "nested/VCRUNTIME140_1.dll"):
        with pytest.raises(ValueError, match="Unexpected"):
            release.check_runtime({**files, name: "extra"}, text, tmp_path)
    (tmp_path / "VCRUNTIME140.dll").write_bytes(b"changed")
    with pytest.raises(ValueError, match="differs from CPython"):
        release.check_runtime(files, text, tmp_path)


def test_offline_runtime_references(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    python = tmp_path / "python.zip"
    webview = tmp_path / "webview.nupkg"
    with ZipFile(python, "w") as archive:
        archive.writestr("vcruntime140.dll", b"runtime")
        archive.writestr("_example.pyd", b"extension")
        archive.writestr("LICENSE.txt", b"Python\r\nterms")
    with ZipFile(webview, "w") as archive:
        archive.writestr("runtimes/win-x64/native/WebView2Loader.dll", b"loader")
        archive.writestr("LICENSE.txt", b"SDK   \r\nlicense")
        archive.writestr("NOTICE.txt", b"SDK notice")
    monkeypatch.setattr(release, "PYTHON_ZIP", release.digest(python))
    monkeypatch.setattr(release, "WEBVIEW_NUPKG", release.digest(webview))
    files = {"sentry-runtime/VCRUNTIME140.dll": sha256(b"runtime").hexdigest(),
             "sentry-runtime/_example.pyd": sha256(b"extension").hexdigest(),
             "sentry-runtime/tree_sitter/_binding.pyd": "separately reviewed",
             "WebView2Loader.dll": sha256(b"loader").hexdigest()}
    text = "Python\nterms\nSDK\nlicense\nSDK notice"
    check = release.check_runtime_references
    check(files, text, python, webview)
    for name in ("sentry-runtime/VCRUNTIME140.dll", "sentry-runtime/_example.pyd",
                 "sentry-runtime/extra.dll", "WebView2Loader.dll"):
        with pytest.raises(ValueError, match="mismatch"):
            check({**files, name: "changed"}, text, python, webview)
    for word in ("terms", "license", "notice"):
        with pytest.raises(ValueError, match="mismatch"):
            check(files, text.replace(word, ""), python, webview)
    for archive in (webview, python):
        archive.write_bytes(b"invalid archive")
        with pytest.raises(ValueError, match=f"Unrecognized reference archive {archive.name}"):
            check(files, text, python, webview)


def test_installer_requires_download_only_webview2(monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    script = """  SetCompressor /SOLID "zlib"
!define INSTALLMODE "currentUser"
!define INSTALLWEBVIEW2MODE "downloadBootstrapper"
!define WEBVIEW2BOOTSTRAPPERPATH ""
!define WEBVIEW2INSTALLERPATH ""
"""
    release.check_installer_script(script)
    for old in ("downloadBootstrapper", "WEBVIEW2BOOTSTRAPPERPATH", "WEBVIEW2INSTALLERPATH"):
        with pytest.raises(ValueError, match="WebView2"):
            release.check_installer_script(script.replace(old, "changed"))


def test_notice_catalog_keeps_attributions_and_exact_sources(tmp_path):
    source = tmp_path / "example-1.crate"
    source.write_bytes(b"synthetic fixture")
    book = notices["Catalog"]()
    book.add("Example A", ["shared text"])
    book.add("Example B", ["shared text"])
    book.sources[source.name] = source
    book.write(tmp_path, book.render())
    text = (tmp_path / notices["NOTICE"]).read_text("utf8")
    assert "Example A\nExample B" in text and text.count("shared text") == 1
    assert sha256(source.read_bytes()).hexdigest() in text
    with ZipFile(tmp_path / notices["SOURCES"]) as archive:
        assert archive.read(source.name) == source.read_bytes()


def test_missing_text_and_sources_block_notices(tmp_path):
    book = notices["Catalog"]()
    for documents in ([], ["   "]):
        with pytest.raises(ValueError, match="license"):
            book.add("Missing", documents)
    with pytest.raises(ValueError, match="source inventory"):
        book.render()


def test_notice_change_needs_review_even_at_same_version(tmp_path):
    book = notices["Catalog"]()
    source = tmp_path / "example-1.crate"
    source.write_bytes(b"source")
    book.sources[source.name] = source
    book.add("Example 1.0", ["first notice"])
    reviewed = tmp_path / "reviewed.json"
    fingerprint = sha256(book.render().encode()).hexdigest()
    reviewed.write_text('{"notices_sha256": "' + fingerprint + '"}', encoding="utf8")
    book.add("Example 1.0", ["another notice"])
    with pytest.raises(ValueError, match="Review"):
        notices["check_review"]({"notices_sha256": sha256(book.render().encode()).hexdigest()},
                                reviewed, False)


def test_changed_inventory_requires_review(tmp_path):
    review = notices["check_review"]
    path = tmp_path / "reviewed.json"
    with pytest.raises(ValueError, match="Review"):
        review({}, path, False)
    path.write_text('{"dependency": "1"}', encoding="utf8")
    assert not review({"dependency": "1"}, path, False)
    with pytest.raises(ValueError, match="Review"):
        review({"dependency": "2"}, path, False)
    assert "Do not distribute" in review({"dependency": "2"}, path, True)


def test_windows_imports_must_resolve_without_developer_tools(monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    files = {"webview2loader.dll", "sentry-runtime/python314.dll"}
    desktop, python = "Sentry.exe", "sentry-runtime/_ssl.pyd"
    release.check_imports(desktop, 0x8664, {"kernel32.dll", "webview2loader.dll"}, files)
    release.check_imports(python, 0x8664, {"api-ms-win-crt-stdio-l1-1-0.dll", "python314.dll"}, files)
    release.check_imports(release.SETUP, 0x14C, {"shell32.dll"}, files)
    for name, module in [(desktop, "libwinpthread-1.dll"), (python, "vcruntime140d.dll"),
                         (desktop, "python314.dll"), (python, "api-ms-win-unknown.dll"),
                         (release.SETUP, "webview2loader.dll")]:
        with pytest.raises(ValueError, match="Review dependency"):
            release.check_imports(name, 0x14C if name == release.SETUP else 0x8664, {module}, files)
    with pytest.raises(ValueError, match="architecture"):
        release.check_imports(python, 0x14C, set(), files)


def test_installer_identity_set_before_signing(monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    portable = b"before__TAURI_BUNDLE_TYPE_VAR_UNKafter"
    installed = b"before__TAURI_BUNDLE_TYPE_VAR_NSSafter"
    assert release.installer_binary(portable) == installed
    for unexpected in (installed, portable * 2, b"missing"):
        with pytest.raises(ValueError, match="bundle type marker"):
            release.installer_binary(unexpected)


def test_portable_contents_must_match_exactly(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    verify = run_path(str(TOOLS / "verify_release.py"))
    path = tmp_path / "package.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("THIRD-PARTY-NOTICES.txt", b"notice")
        archive.writestr("sentry-runtime/library.dll", b"test")
    files = {"THIRD-PARTY-NOTICES.txt": sha256(b"notice").hexdigest(),
             "sentry-runtime/library.dll": sha256(b"test").hexdigest()}
    verify["portable_files"](path, files)
    with pytest.raises(ValueError, match="missing"):
        verify["portable_files"](path, {**files, "THIRD-PARTY-SOURCES.zip": "missing"})
    with pytest.raises(ValueError, match="mismatch"):
        verify["portable_files"](path, {**files, "THIRD-PARTY-NOTICES.txt": "modified"})
    with ZipFile(path, "a") as archive:
        archive.writestr("unexpected.dll", b"test")
    with pytest.raises(ValueError, match="Unexpected"):
        verify["portable_files"](path, files)
    with pytest.raises(ValueError, match="Duplicate"):
        verify["check_names"](["item", "item"], {"item"})


@pytest.mark.parametrize(("file", "change", "error"), [
    ("desktop/package-lock.json", "root-version", "Inconsistent"),
    ("desktop/package.json", "public", "publication flags"),
    ("desktop/src-tauri/tauri.conf.json", "license", "license metadata"),
    ("pyproject.toml", "too-large", "numeric Windows"),
    ("LICENSE", "truncate", "copyright"),
    ("src/sentry_inspector/__init__.py", "mismatch", "scanner version"),
])
def test_release_preflight_fails_on_drift(monkeypatch, file, change, error):
    monkeypatch.syspath_prepend(str(TOOLS))
    import verify_release as release

    original = release.read
    version = release.check_version()

    def changed(path):
        text = original(path)
        if path != release.ROOT / file:
            return text
        if change == "truncate":
            return text[:-15]
        if change == "mismatch":
            return text.replace(version, "99.99.99")
        if change == "too-large":
            return text.replace(version, "0.65536.0")
        data = json.loads(text)
        if change == "root-version":
            data["packages"][""]["version"] = "99.99.99"
        elif change == "public":
            data["private"] = False
        else:
            data["bundle"]["license"] = "UNLICENSED"
        return json.dumps(data)

    monkeypatch.setattr(release, "read", changed)
    with pytest.raises(ValueError, match=error):
        release.check_version()
