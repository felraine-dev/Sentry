"""Test cold imports in new isolated interpreters, outside pytest's module cache."""
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_cli_version_matches_project(tmp_path):
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "sentry.py"), "--version"],
                            cwd=tmp_path, check=True, capture_output=True, text=True, timeout=10)
    assert result.stdout.strip() == f"Sentry {version}"
    assert not result.stderr


@pytest.mark.parametrize("mode", ["catalog", "local", "parser"])
def test_unneeded_analyzers_are_not_loaded_at_startup(mode, tmp_path):
    (tmp_path / "sample.txt").write_bytes(b"example")
    probe = """
import sys
sys.path.insert(0, sys.argv[1])
mode = sys.argv[2]
if mode == "parser":
    from sentry_inspector import syntax_worker
else:
    from sentry_inspector.cli import main
    args = (["rules", "list", "--format", "json"] if mode == "catalog" else
            ["scan", sys.argv[3], "--desktop-rows", "--osv-preview"])
    assert main(args) == 0
unused = {"github", "archive", "osv", "python_dependencies", "agent_config"}
if mode != "local":
    unused.update({"scanner", "filesystem", "rows"})
if mode == "parser":
    unused.update({"rules", "cli"})
assert not {f"sentry_inspector.{name}" for name in unused}.intersection(sys.modules)
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", probe, str(ROOT / "src"), mode, str(tmp_path)],
                   cwd=ROOT, check=True, timeout=30, stdout=subprocess.DEVNULL)


def test_public_api_still_exports_original_objects():
    from sentry_inspector import Limits, scan, scan_github, github, scanner
    assert (Limits, scan, scan_github) == (scanner.Limits, scanner.scan, github.scan_github)
