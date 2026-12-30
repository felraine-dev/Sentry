# Both Windows layouts must use the same inspected dependency set.
from pathlib import Path
from runpy import run_path
import sys
import sysconfig

builder = run_path(str(Path(SPECPATH) / "build_sidecar.py"))
root = builder["ROOT"]
analysis = Analysis([str(root / "sentry.py")], pathex=[str(root / "src")],
                    excludes=["pytest", "tkinter"])
binaries = list(builder["runtime_binaries"](
    analysis.binaries, Path(sys.base_prefix), Path(sysconfig.get_path("platlib")).resolve()
))
archive = PYZ(analysis.pure)
desktop = EXE(archive, analysis.scripts, [], exclude_binaries=True, upx=False,
              name="sentry-engine", contents_directory="sentry-runtime", console=True)
COLLECT(desktop, binaries, analysis.datas, upx=False, name="sentry-engine")
EXE(archive, analysis.scripts, binaries, analysis.datas, [],
    name=builder["CLI"], upx=False, console=True)
