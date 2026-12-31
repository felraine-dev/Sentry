# Both Windows layouts must use the same inspected dependency set.
from pathlib import Path
from runpy import run_path
import sys
import sysconfig
import tomllib

from PyInstaller.utils.win32 import versioninfo as vi

builder = run_path(str(Path(SPECPATH) / "build_sidecar.py"))
root = builder["ROOT"]
version = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
numeric = (*map(int, version.split(".")), 0)
copyright_line = (root / "LICENSE").read_text("utf-8").splitlines()[2]
strings = [
    vi.StringStruct("ProductName", "Sentry"),
    vi.StringStruct("FileDescription", "Sentry repository scanner"),
    vi.StringStruct("LegalCopyright", copyright_line),
    vi.StringStruct("ProductVersion", version),
    vi.StringStruct("FileVersion", version),
]
resource = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=numeric, prodvers=numeric),
    kids=[vi.StringFileInfo([vi.StringTable("040904B0", strings)]),
          vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])])],
)
analysis = Analysis([str(root / "sentry.py")], pathex=[str(root / "src")],
                    excludes=["pytest", "tkinter"])
binaries = list(builder["runtime_binaries"](
    analysis.binaries, Path(sys.base_prefix), Path(sysconfig.get_path("platlib")).resolve()
))
archive = PYZ(analysis.pure)
desktop = EXE(archive, analysis.scripts, [], exclude_binaries=True, upx=False, version=resource,
              name="sentry-engine", contents_directory="sentry-runtime", console=True)
COLLECT(desktop, binaries, analysis.datas, upx=False, name="sentry-engine")
EXE(archive, analysis.scripts, binaries, analysis.datas, [],
    name=builder["CLI"], upx=False, console=True, version=resource)
