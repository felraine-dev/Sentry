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
