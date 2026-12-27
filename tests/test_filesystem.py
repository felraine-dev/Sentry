"""Controlled replacement and budget tests in private temporary trees."""
import os

import pytest

from sentry_inspector import Limits, scan
from sentry_inspector import filesystem as fs


def test_replacement_between_stat_and_open_is_not_read(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "data"
    target.write_bytes(b"abcdefgh")
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"87654321")
    original = fs.read_file

    def replace_then_open(*args):
        replacement.replace(target)
        return original(*args)

    monkeypatch.setattr(fs, "read_file", replace_then_open)
    report = scan(root)
    assert report["coverage"]["bytes_read"] == 0
    assert report["skipped"] == [{"path": "data", "reason": "changed_entry"}]


def test_post_read_change_discards_content_and_charges_budget(tmp_path, monkeypatch):
    (tmp_path / "sample").write_bytes(b"\xe2\x80\xae" * 32000)
    check = fs.verify_file
    calls = []

    def changed(info, expected):
        check(info, expected)
        calls.append(info)
        if len(calls) == 2:
            raise fs.Rejected("changed_entry")

    monkeypatch.setattr(fs, "verify_file", changed)
    report = scan(tmp_path)
    assert report["coverage"]["bytes_read"] == 96000
    assert report["skipped"][0]["reason"] == "changed_entry"
    assert not report["findings"]


def test_chunked_reads_and_size_limit(tmp_path):
    (tmp_path / "sample").write_bytes(b"X" * 70000)
    chunks = []
    with fs.open_root(tmp_path) as (fd, _):
        info = fs.metadata(fd, "sample")
        with pytest.raises(fs.Rejected, match="file_size_limit"):
            fs.read_file(fd, "sample", info, 60000, chunks.append)
        assert not chunks
        assert len(fs.read_file(fd, "sample", info, 70000, chunks.append)) == 70000
    assert sum(chunks) == 70000 and max(chunks) <= 65536
    assert scan(tmp_path, Limits(max_total_bytes=69999))["coverage"]["bytes_read"] == 0


def test_directory_swapped_before_descent(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    folder = root / "nested"
    folder.mkdir(parents=True)
    outside = tmp_path / "unrelated"
    outside.mkdir()
    (outside / "secret").write_text("\u202e", encoding="utf-8")
    original = fs.directory

    def replace(parent, parts, expected=None):
        if parts == ("nested",):
            folder.rename(tmp_path / "original")
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(outside), str(folder))
            else:
                folder.symlink_to(outside, target_is_directory=True)
        return original(parent, parts, expected)

    monkeypatch.setattr(fs, "directory", replace)
    report = scan(root)
    assert report["status"] == "partial"
    assert report["skipped"][0]["path"] == "nested"
    assert report["coverage"]["bytes_read"] == 0
    assert not report["inventory"]["files"] and not report["findings"]


def test_reject_empty_root_and_nul(tmp_path):
    for path in ("", "a\0b"):
        with pytest.raises(fs.Rejected):
            scan(path)
    with fs.open_root(tmp_path) as (parent, _):
        for name in ("a\0b", "../file", "stream:alt", "a\\b"):
            with pytest.raises(fs.Rejected):
                fs.child_fd(parent, name, False)


def test_repeated_directory_identity_is_not_descended_twice(tmp_path, monkeypatch):
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "item").write_text("example")
    original = fs.entries

    def repeat_directory(fd):
        for item in original(fd):
            yield item
            if item[0] == "folder":
                yield item

    monkeypatch.setattr(fs, "entries", repeat_directory)
    report = scan(tmp_path)
    assert report["skipped"] == [{"path": "folder", "reason": "repeated_directory"}]
    assert report["coverage"]["files_found"] == 1


def test_abort_releases_enumeration_and_file_handles(tmp_path):
    folder = tmp_path / "repo"
    folder.mkdir()
    for n in range(5):
        (folder / str(n)).write_text("example")
    for _ in range(5):
        result = scan(folder, Limits(max_entries=1))
        assert result["coverage"]["stopped_reason"] == "entry_limit"
    renamed = folder.rename(tmp_path / "renamed")
    assert scan(renamed)["coverage"]["files_found"] == 5
