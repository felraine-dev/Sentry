"""Profile and reporting contracts use inert fixtures only."""
import json

import pytest

from sentry_inspector.cli import main


@pytest.mark.parametrize("profile,files,seconds,download,expanded", [
    ("standard", 20_000, 60, 32, 64),
    ("deep", 100_000, 600, 256, 512),
    ("large", 500_000, 1800, 1024, 1536),
])
def test_scan_profiles(profile, files, seconds, download, expanded, tmp_path, capsys):
    (tmp_path / "README.md").write_text("Sample")
    assert main(["scan", str(tmp_path), "--profile", profile, "--format", "json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["profile"] == profile
    limits = report["limits"]
    assert limits["max_files"] == files
    assert limits["max_entries"] == files * 3 // 2
    assert limits["max_seconds"] == seconds
    assert limits["max_download_bytes"] == download << 20
    assert limits["max_extracted_bytes"] == limits["max_total_bytes"] == expanded << 20
    assert limits["max_zip_ratio"] == 200 and limits["max_depth"] == 32


def test_overrides_are_explicit_and_bounded(tmp_path, capsys):
    args = ["scan", str(tmp_path), "--profile", "deep", "--format", "json", "--max-files"]
    assert main([*args, "42"]) == 0
    assert json.loads(capsys.readouterr().out)["limits"]["max_files"] == 42
    assert main([*args, "0"]) == 2
