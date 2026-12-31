"""Profile and reporting contracts use inert fixtures only."""
import json
from io import BytesIO
from zipfile import ZipFile

import pytest

from sentry_inspector.cli import main
from sentry_inspector.filesystem import Rejected
from sentry_inspector.scanner import Limits, scan_snapshot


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
    assert limits["max_entries"] == (1_050_000 if profile == "large" else files * 3 // 2)
    if profile == "large":
        assert limits["max_index_bytes"] == 160 << 20
    assert limits["max_seconds"] == seconds
    assert limits["max_download_bytes"] == download << 20
    assert limits["max_extracted_bytes"] == limits["max_total_bytes"] == expanded << 20
    assert limits["max_zip_ratio"] == 200 and limits["max_depth"] == 32


def test_overrides_are_explicit_and_bounded(tmp_path, capsys):
    args = ["scan", str(tmp_path), "--profile", "deep", "--format", "json", "--max-files"]
    assert main([*args, "42"]) == 0
    assert json.loads(capsys.readouterr().out)["limits"]["max_files"] == 42
    assert main([*args, "0"]) == 2


def test_private_row_stream_preserves_inventory_and_skips(tmp_path, capsys):
    (tmp_path / "note.txt").write_text("ok")
    (tmp_path / "sample.bin").write_bytes(b"\0")
    args = ["scan", str(tmp_path), "--format", "json", "--profile", "large"]
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert main([*args, "--desktop-rows"]) == 1
    *rows, summary = capsys.readouterr().out.splitlines()
    streamed = json.loads(summary)
    assert streamed["inventory"]["files"] == streamed["skipped"] == []
    for tag, expected in [("F", report["inventory"]["files"]), ("S", report["skipped"])]:
        assert [json.loads(r[2:]) for r in rows if r.startswith(tag + "\t")] == expected
    assert streamed["coverage"]["skip_counts"] == {"binary": 1}
    assert streamed["coverage"]["files_found"] == 2
    assert streamed["inventory"]["extensions"] == report["inventory"]["extensions"]


def test_exclusions_are_explicit_and_reported(tmp_path, capsys):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Build").mkdir()
    (tmp_path / "src" / "Build" / "note.txt").write_text("inert")
    (tmp_path / "build.txt").write_text("kept")
    args = ["scan", str(tmp_path), "--format", "json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["coverage"]["files_found"] == 2
    assert main([*args, "--exclude-generated"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["coverage"]["files_found"] == 1
    assert result["skipped"] == [{"path": "src/Build", "reason": "excluded_directory"}]


def test_exclusions_do_not_bypass_metadata_checks():
    for unsafe in (False, True):
        archive = BytesIO()
        with ZipFile(archive, "w") as z:
            z.writestr("root/node_modules/demo.txt", "text")
            z.writestr("root/node_modules/../escape" if unsafe else "root/node_modules/more", "")
            z.writestr("root/README.md", "ok")
        if unsafe:
            with pytest.raises(Rejected):
                scan_snapshot(archive, Limits(), exclude_generated=True)
        else:
            report = scan_snapshot(archive, Limits(), exclude_generated=True)
            assert report["coverage"]["files_found"] == 1
            assert report["coverage"]["bytes_read"] == 2
            assert report["skipped"] == [{"path": "node_modules", "reason": "excluded_directory"}]
