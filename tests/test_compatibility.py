"""Synthetic release records. No signing, installation or guest OS is involved."""
import json
from pathlib import Path

import pytest


@pytest.fixture
def kit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import prepare_compatibility
    return prepare_compatibility


@pytest.mark.parametrize(("version", "accepted"), [
    ("3.50.2", False), ("3.53.99", False), ("3.9.0", False),
    ("3.54.0", True), ("3.54.0.1", True), ("3.100.0", True), ("3.54.0-rc1", False),
])
def test_review_bundled_sqlite_version(kit, version, accepted):
    notices = f"Component list\nSQLite {version} (bundled)\nOther notices\n"
    assert kit.check_bundled_sqlite(notices) is accepted


def test_missing_or_conflicting_sqlite_version_blocks_release(kit):
    assert not kit.check_bundled_sqlite("SQLite 3.54.0 (system)\n")
    assert not kit.check_bundled_sqlite("SQLite 3.50.2 (bundled)\nSQLite 3.54.0 (bundled)\n")


def write_matrix(folder, manifest):
    for target, build in (("Windows10", 19045), ("Windows11", 26100)):
        for layout in ("installed", "portable"):
            record = dict(manifest, manifest="test", build=build, target=target, package=layout,
                          environment="Disposable", status="passed", stage="complete", webview2="1.2.3.4")
            (folder / f"result-{target}-{layout}.json").write_text(json.dumps(record), "utf8")


@pytest.mark.parametrize("change", [
    {"environment": "Development"}, {"status": "failed"}, {"build": 26300},
    {"webview2": "0.0.0.0"}, {"stage": "scanner"}, {"zip": "older"},
    {"setup": "older"}, {"version": "0.1.0"}, {"manifest": "other"}, {"signed": False},
])
def test_coverage_requires_matching_signed_guest_reports(kit, tmp_path, change):
    manifest = dict(schema=1, version="0.2.0", zip="portable", setup="setup", signed=True)
    write_matrix(tmp_path, manifest)
    assert kit.check_results(tmp_path, manifest, "test")
    path = tmp_path / "result-Windows10-installed.json"
    record = json.loads(path.read_text("utf8"))
    path.write_text(json.dumps({**record, **change}), "utf8")
    assert not kit.check_results(tmp_path, manifest, "test")


def test_failure_or_invalid_report_cannot_be_hidden_by_a_pass(kit, tmp_path):
    manifest = dict(schema=1, version="0.2.0", zip="portable", setup="setup", signed=True)
    write_matrix(tmp_path, manifest)
    record = json.loads((tmp_path / "result-Windows11-portable.json").read_text("utf8"))
    extra = tmp_path / "result-extra.json"
    for item in ("malformed", "[]", json.dumps({**record, "status": "failed"})):
        extra.write_text(item, "utf8")
        assert not kit.check_results(tmp_path, manifest, "test")


@pytest.mark.parametrize("invalid", ["duplicate_status", "boolean_schema", "nested_json"])
def test_ambiguous_or_malformed_results_block_readiness(kit, tmp_path, invalid, capsys):
    manifest = dict(schema=1, version="0.2.0", zip="portable", setup="setup", signed=False)
    write_matrix(tmp_path, manifest)
    path = tmp_path / "result-Windows10-portable.json"
    text = path.read_text("utf8")
    if invalid == "duplicate_status":
        text = '{"status":"failed",' + text[1:]
    elif invalid == "boolean_schema":
        text = json.dumps({**json.loads(text), "schema": True})
    else:
        text = "[" * 2000 + "]" * 2000
    path.write_text(text, "utf8")
    assert not kit.check_results(tmp_path, manifest, "test")
    assert "Invalid or mismatched reports requiring review: 1" in capsys.readouterr().out


def test_first_beta_accepts_complete_unsigned_reports_only(kit, tmp_path, capsys):
    manifest = dict(schema=1, version="0.2.0", zip="portable", setup="setup", signed=False)
    assert not kit.check_results(tmp_path, manifest, "test")
    assert "Unsigned first beta" in capsys.readouterr().out
    write_matrix(tmp_path, manifest)
    assert kit.check_results(tmp_path, manifest, "test")
    path = tmp_path / "result-Windows11-portable.json"
    report = json.loads(path.read_text("utf8"))
    for change in ({"environment": "Development"}, {"signed": True}, {"status": "failed"},
                   {"manifest": "wrong"}, {"setup": "other"}, {"zip": "other"}):
        path.write_text(json.dumps({**report, **change}), "utf8")
        assert not kit.check_results(tmp_path, manifest, "test")


@pytest.mark.parametrize("version", ["0.1.0", "0.2.1", "1.0.0"])
def test_unsigned_permission_does_not_transfer_to_other_versions(kit, tmp_path, version):
    manifest = dict(schema=1, version=version, zip="portable", setup="setup", signed=False)
    write_matrix(tmp_path, manifest)
    assert not kit.check_results(tmp_path, manifest, "test")
    manifest["signed"] = True
    write_matrix(tmp_path, manifest)
    assert kit.check_results(tmp_path, manifest, "test")


def test_beta_notes_require_disclosure_and_both_matching_hashes(kit):
    manifest = {"setup": "1" * 64, "zip": "2" * 64}
    rows = [f"| `{name}` | `{manifest[key]}` |" for name, key in ((kit.SETUP, "setup"), (kit.PORTABLE, "zip"))]
    text = "# Release\n\n**Unsigned first beta**\n\n" + "\n".join(rows)
    kit.check_beta_notes(manifest, text)
    for change in (text.replace("Unsigned", "Signed"), text.replace("1" * 64, "0" * 64),
                   text.replace(rows[1], ""), text + "\n" + rows[0]):
        with pytest.raises(ValueError, match="RELEASE_NOTES"):
            kit.check_beta_notes(manifest, change)


def test_signed_kit_reuses_only_the_corresponding_build(kit, tmp_path, monkeypatch):
    source = tmp_path / "unsigned"
    destination = tmp_path / "signed"
    monkeypatch.setattr(kit, "DIST", source)
    for folder in (source, destination):
        folder.mkdir()
        for name in (kit.SETUP, kit.PORTABLE):
            (folder / name).write_text(folder.name, "ascii")
    targets = {kit.SETUP: kit.digest(destination / kit.SETUP), "sentry-engine.exe": "scanner",
               "portable/Sentry.exe": "portable", "installed/Sentry.exe": "installed",
               "uninstall.exe": "uninstaller"}
    report = dict(mode="signed", version="0.2.0", unsigned_inputs=kit.package_hashes(source),
                  packages=kit.package_hashes(destination), targets=targets)
    (tmp_path / "signed.json").write_text(json.dumps(report), "utf8")
    portable, installed = {"LICENSE.txt": "original"}, {"LICENSE.txt": "original"}
    assert kit.signed_payload(destination, "0.2.0", portable, installed) == "uninstaller"
    for files, variant in ((portable, "portable"), (installed, "installed")):
        assert files == {"LICENSE.txt": "original", "sentry-engine.exe": "scanner", "Sentry.exe": variant}
    (source / kit.SETUP).write_bytes(b"modified")
    with pytest.raises(ValueError, match="inputs changed"):
        kit.signed_payload(destination, "0.2.0", {}, {})
