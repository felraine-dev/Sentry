"""Build the desktop runtime and standalone Windows CLI from one trusted checkout."""
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]
BINARY = "sentry-engine-x86_64-pc-windows-msvc"


def main():
    if sysconfig.get_platform() != "win-amd64":
        raise SystemExit("Use a native 64-bit x86 Windows Python environment.")
    if version("pyinstaller") != "6.22.3":
        raise SystemExit("Install the pinned build extra first.")
    build = ROOT / "build" / "sidecar"
    build.mkdir(parents=True, exist_ok=True)
    # Desktop scans launch fresh processes. Ship their runtime alongside the
    # executable so each scan doesn't have to extract the same libraries.
    for name, layout in (
        ("sentry-engine", ["--onedir", "--contents-directory", "sentry-runtime"]),
        (BINARY, ["--onefile"]),
    ):
        subprocess.run([
            sys.executable, "-I", "-B", "-m", "PyInstaller", *layout, "--console",
            "--noupx", "--noconfirm", "--log-level", "WARN", "--name", name,
            "--paths", str(ROOT / "src"), "--specpath", str(build),
            "--workpath", str(build / "work"), "--distpath", str(ROOT / "dist"),
            "--exclude-module", "pytest", "--exclude-module", "tkinter",
            str(ROOT / "sentry.py"),
        ], cwd=ROOT, check=True)
    print(ROOT / "dist" / "sentry-engine" / "sentry-engine.exe")
    print(ROOT / "dist" / (BINARY + ".exe"))


if __name__ == "__main__":
    main()
