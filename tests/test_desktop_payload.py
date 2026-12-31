"""Run the pre-launch checks on inert text. No fixture is ever started."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess

import pytest

PWSH = shutil.which("pwsh")
HELPER = Path(__file__).resolve().parents[1] / "tools/desktop_payload.ps1"
pytestmark = pytest.mark.skipif(os.name != "nt" or not PWSH, reason="Windows PowerShell 7 test")


def check(folder, command, error=None):
    script = "$ErrorActionPreference='Stop'; . $env:SENTRY_TEST_HELPER; " + command
    result = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                            env={**os.environ, "SENTRY_TEST_HELPER": str(HELPER)}, cwd=folder,
                            capture_output=True, text=True, timeout=20)
    if error is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0 and error in result.stderr, result.stderr


def test_package_digest_required_before_extraction(tmp_path):
    data = b"only a fixture"
    package = tmp_path / "test.zip"
    package.write_bytes(data)
    manifest = tmp_path / "SHA256SUMS.txt"
    row = f"{sha256(data).hexdigest()}  test.zip\n"
    command = "Assert-TestPackage (Join-Path $PWD 'test.zip')"
    manifest.write_text(row)
    check(tmp_path, command)
    manifest.write_text(row * 2)
    check(tmp_path, command, "ambiguous")
    manifest.write_text(row)
    package.write_bytes(b"changed")
    check(tmp_path, command, "stale")


def test_desktop_launch_checks_binary_identity_and_layout(tmp_path):
    app, build = tmp_path / "app", tmp_path / "build"
    app.mkdir()
    build.mkdir()
    desktop = b"test __TAURI_BUNDLE_TYPE_VAR_UNK fixture"
    (build / "sentry-desktop.exe").write_bytes(desktop)
    (app / "Sentry.exe").write_bytes(desktop)
    for name in ("sentry-engine.exe", "WebView2Loader.dll", "Inter-LICENSE.txt"):
        for folder in (app, build):
            (folder / name).write_text(name)
    command = "Assert-DesktopPayload app build "
    check(tmp_path, command + "Portable")
    for name in ("Sentry.exe", "sentry-engine.exe", "WebView2Loader.dll"):
        path = app / name
        before = path.read_bytes()
        path.write_bytes(b"changed")
        check(tmp_path, command + "Portable", "Unexpected desktop content")
        path.write_bytes(before)
    (app / "Sentry.exe").write_bytes(desktop.replace(b"UNK", b"NSS"))
    check(tmp_path, command + "Installer")
    check(tmp_path, command + "Portable", "Unexpected desktop content")
    (app / "uninstall.exe").touch()
    check(tmp_path, command + "Installed")
    check(tmp_path, command + "Installer", "Unexpected desktop package entry")
    (app / "extra.dll").touch()
    check(tmp_path, command + "Installed", "Unexpected desktop package entry")
