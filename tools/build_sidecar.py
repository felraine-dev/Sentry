"""Build an x64 Windows sidecar in dist. Run only from the trusted checkout."""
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
    subprocess.run([
        sys.executable, "-I", "-B", "-m", "PyInstaller", "--onefile", "--console",
        "--noupx", "--noconfirm", "--log-level", "WARN", "--name", BINARY,
        "--paths", str(ROOT / "src"), "--specpath", str(build),
        "--workpath", str(build / "work"), "--distpath", str(ROOT / "dist"),
        "--exclude-module", "pytest", "--exclude-module", "tkinter",
        str(ROOT / "sentry.py"),
    ], cwd=ROOT, check=True)
    print(ROOT / "dist" / (BINARY + ".exe"))


if __name__ == "__main__":
    main()
