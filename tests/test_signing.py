"""Signing preparation tests use inert data, without publisher credentials."""
from argparse import Namespace
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
def signing(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import prepare_signing
    return prepare_signing


def test_no_implicit_signing(signing, monkeypatch, tmp_path):
    options = Namespace(sign=False, sign_tool=None, thumbprint=None, timestamp_url=None)
    for key in ("SENTRY_TIMESTAMP", "SENTRY_SIGNER", "SENTRY_SIGNTOOL"):
        monkeypatch.setenv(key, "inherited")
    env = signing.signing_environment(options, tmp_path)
    assert not any(k in env for k in ("SENTRY_TIMESTAMP", "SENTRY_SIGNER", "SENTRY_SIGNTOOL"))
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(tmp_path)
    options.thumbprint = "0" * 40
    with pytest.raises(ValueError, match="explicit --sign"):
        signing.signing_environment(options, tmp_path)
    options.sign = True
    with pytest.raises(ValueError, match="Signing requires"):
        signing.signing_environment(options, tmp_path)


def test_staging_leaves_verified_inputs_intact(signing, monkeypatch, tmp_path):
    monkeypatch.setattr(signing, "DIST", tmp_path)
    data = {"Sentry.exe": b"__TAURI_BUNDLE_TYPE_VAR_UNK", "sentry-engine.exe": b"engine",
            "sentry-runtime/test.dll": b"library"}
    with ZipFile(tmp_path / signing.PORTABLE, "w") as z:
        for name, content in data.items():
            z.writestr(name, content)
    original = (tmp_path / signing.PORTABLE).read_bytes()
    portable = {n: sha256(b).hexdigest() for n, b in data.items()}
    embedded = b"__TAURI_BUNDLE_TYPE_VAR_NSS"
    installed = {**portable, "Sentry.exe": sha256(embedded).hexdigest()}
    source, desktop = signing.stage_payload(tmp_path / "working", portable, installed)
    assert desktop.read_bytes() == embedded
    assert {n: (source / n).read_bytes() for n in data} == data
    assert (tmp_path / signing.PORTABLE).read_bytes() == original
    with pytest.raises(ValueError, match="Wrong NSIS"):
        signing.stage_payload(tmp_path / "wrong", portable, portable)
    with pytest.raises(ValueError, match="Changed ZIP"):
        signing.stage_payload(tmp_path / "changed", installed, installed)
    with pytest.raises(ValueError, match="Unsafe"):
        signing.stage_payload(tmp_path / "escape", {"../outside": ""}, installed)


TEMPLATE = """SetCompressor /SOLID "zlib"
!define INSTALLMODE "currentUser"
!define INSTALLWEBVIEW2MODE "downloadBootstrapper"
!define WEBVIEW2BOOTSTRAPPERPATH ""
!define WEBVIEW2INSTALLERPATH ""
!define MAINBINARYSRCPATH "original"
!define OUTFILE "nsis-output.exe"
!define UNINSTALLERSIGNCOMMAND ""
!if "${UNINSTALLERSIGNCOMMAND}" != ""
  !uninstfinalize '${UNINSTALLERSIGNCOMMAND}'
!endif
  File "${MAINBINARYSRCPATH}"
  File /a "/oname=sentry-engine.exe" "original sidecar"
"""


@pytest.mark.parametrize("sign,action", [(False, "Capture"), (True, "SignUninstaller")])
def test_nsis_stages_only_reviewed_files(signing, tmp_path, sign, action):
    source = tmp_path / "with spaces"
    app = tmp_path / "installed" / "Sentry.exe"
    files = {"Sentry.exe", "sentry-engine.exe"}
    script = signing.nsis_script(TEMPLATE, source, app, files, sign)
    assert str(app) in script and str(source / "sentry-engine.exe") in script
    assert "original" not in script
    assert f'-Action {action} -Path "%1"\' = 0' in script
    assert ("SignUninstaller" in script) == sign
    for change in (TEMPLATE.replace("!uninstfinalize", "!finalize"),
                   TEMPLATE.replace("sentry-engine.exe", "unexpected"),
                   TEMPLATE + TEMPLATE.splitlines()[-1],
                   TEMPLATE.replace("nsis-output.exe", "../setup.exe"),
                   TEMPLATE.replace("downloadBootstrapper", "offlineInstaller")):
        with pytest.raises(ValueError):
            signing.nsis_script(change, source, app, files, sign)
    with pytest.raises(ValueError, match="Missing"):
        signing.nsis_script(TEMPLATE, source, app, files | {"extra.dll"}, sign)


@pytest.mark.parametrize("fail", [True, False])
def test_manifest_waits_for_final_verification(signing, tmp_path, monkeypatch, fail):
    # Exercise orchestration only. Inert byte strings stand in for PE files.
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(signing, "DIST", tmp_path)
    options = Namespace(sign=True, sign_tool=Path(__file__), thumbprint="0" * 40,
                        timestamp_url="https://example.invalid", seven_zip=None, runtime_references=None)
    data = {"Sentry.exe": b"__TAURI_BUNDLE_TYPE_VAR_UNK", "sentry-engine.exe": b"scanner",
            "sentry-runtime/example.dll": b"unchanged"}
    with ZipFile(tmp_path / signing.PORTABLE, "w") as z:
        for name, contents in data.items():
            z.writestr(name, contents)
    (tmp_path / signing.SETUP).write_bytes(b"original")
    portable = {n: sha256(b).hexdigest() for n, b in data.items()}
    installed = {**portable, "Sentry.exe": sha256(signing.installer_binary(data["Sentry.exe"])).hexdigest()}
    monkeypatch.setattr(signing, "verify_unsigned", lambda *_: ("0.0.0", portable, installed))
    monkeypatch.setattr(signing, "check_windows_version", lambda *_: None)
    events = []

    def signature(env, action, path=None):
        events.append((action, path.name if path else None))
        if action == "Sign":
            path.write_bytes(path.read_bytes() + b"-changed")
        if action == "Verify" and path.name == signing.SETUP and fail:
            raise ValueError("final verification failed")

    def build(folder, source, desktop, expected, env, sign):
        assert sign and expected["Sentry.exe"] == signing.digest(desktop)
        assert expected["sentry-engine.exe"] == signing.digest(source / "sentry-engine.exe")
        assert (source / "sentry-runtime/example.dll").read_bytes() == b"unchanged"
        setup, uninstall = folder / "setup.exe", folder / "uninstall.exe"
        setup.write_bytes(b"setup")
        uninstall.write_bytes(b"uninstall")
        return setup, uninstall

    monkeypatch.setattr(signing, "authenticode", signature)
    monkeypatch.setattr(signing, "build_installer", build)
    monkeypatch.setattr(signing, "setup_files", lambda _, files, path: events.append(("check", path.read_bytes())))
    manifest = work / "candidate/SHA256SUMS.txt"
    if fail:
        with pytest.raises(ValueError, match="final verification"):
            signing.prepare(work, options)
        assert not manifest.exists()
    else:
        signing.prepare(work, options)
        assert manifest.read_text("ascii").splitlines() == signing.package_hashes(manifest.parent)
    assert events[:7] == [
        ("Preflight", None), ("Sign", "sentry-engine.exe"), ("Sign", "Sentry.exe"),
        ("Sign", "Sentry.exe"), ("check", b"setup"), ("Sign", signing.SETUP), ("check", b"setup-changed"),
    ]
    assert events[-1] == ("Verify", signing.SETUP)
    assert (tmp_path / signing.SETUP).read_bytes() == b"original"
