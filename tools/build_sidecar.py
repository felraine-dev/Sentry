"""Build the desktop runtime and standalone Windows CLI from one trusted checkout."""
from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]
CLI = "sentry-engine-x86_64-pc-windows-msvc"


def runtime_binaries(entries, python, packages):
    """Keep only CPython and the reviewed grammar wheels, never ambient PATH DLLs."""
    allowed = {python.resolve(), (python / "DLLs").resolve()}
    grammars = {packages / ("tree_sitter" + suffix) for suffix in
                ("", "_python", "_javascript", "_typescript", "_bash", "_powershell")}
    for name, source, kind in entries:
        filename = Path(name).name.lower()
        # Windows 10+ supplies the UCRT and API sets. PyInstaller otherwise
        # picks these up from arbitrary applications in the builder's PATH.
        if filename == "ucrtbase.dll" or filename.startswith("api-ms-win-"):
            continue
        path = Path(source).resolve(strict=True)
        if path.parent not in allowed and not (
            path.parent in grammars and filename.startswith("_binding.") and filename.endswith(".pyd")
        ):
            raise ValueError(f"Unreviewed native dependency for {name}")
        yield name, source, kind


def main():
    if sysconfig.get_platform() != "win-amd64":
        raise SystemExit("Use a native 64-bit x86 Windows Python environment.")
    if version("pyinstaller") != "6.22.3":
        raise SystemExit("Install the pinned build extra first.")
    build = ROOT / "build" / "sidecar"
    build.mkdir(parents=True, exist_ok=True)
    python = Path(sys.base_prefix)
    search = [python, python / "DLLs", Path(os.environ["SystemRoot"]) / "System32"]
    env = dict(os.environ, PATH=os.pathsep.join(map(str, search)),
               PYINSTALLER_CONFIG_DIR=str(build / "cache"))
    subprocess.run([
        sys.executable, "-I", "-B", "-m", "PyInstaller", "--noconfirm", "--clean",
        "--log-level", "WARN", "--workpath", str(build / "work"),
        "--distpath", str(ROOT / "dist"), str(ROOT / "tools" / "sidecars.spec"),
    ], cwd=ROOT, env=env, check=True)
    print(ROOT / "dist" / "sentry-engine" / "sentry-engine.exe")
    print(ROOT / "dist" / (CLI + ".exe"))


if __name__ == "__main__":
    main()
