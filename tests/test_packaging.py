"""Offline regression checks for the Windows packaging tools."""
from pathlib import Path
from runpy import run_path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
runtime_binaries = run_path(str(TOOLS / "build_sidecar.py"))["runtime_binaries"]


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
