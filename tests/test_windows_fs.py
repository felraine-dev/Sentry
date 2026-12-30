"""NTFS integration tests use only disposable directories."""
import os
import stat
from contextlib import contextmanager

import pytest

from sentry_inspector import filesystem as fs, scan

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows handle APIs")
if os.name == "nt":
    import _winapi
    from sentry_inspector import windows_fs as win


@contextmanager
def directory(path):
    fd = win.drive_fd(path.anchor)
    try:
        for name in path.parts[1:]:
            child = win.child_fd(fd, name, directory=True)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def test_handles_stay_bound_across_directory_replacement(tmp_path):
    original = tmp_path / "initial"
    original.mkdir()
    (original / "inside").write_bytes(b"inside")
    outside = tmp_path / "unrelated"
    outside.mkdir()
    (outside / "outside").write_bytes(b"other")
    with directory(original) as parent:
        original.rename(tmp_path / "renamed")
        _winapi.CreateJunction(str(outside), str(original))
        assert [name for name, *_ in win.entries(parent)] == ["inside"]
        with pytest.raises(OSError):
            win.child_fd(parent, "outside", directory=False)
        file = win.child_fd(parent, "inside", directory=False)
        with os.fdopen(file, "rb") as stream:
            assert stream.read() == b"inside"
    with directory(tmp_path) as parent:
        with pytest.raises(OSError):
            win.child_fd(parent, "initial", directory=True)


def test_directory_buffer_boundaries_and_identity(tmp_path):
    names = {"sample_" + str(i) + "_" * 120 for i in range(215)}
    names.add("unicode_\U0001f6e1.txt")
    for name in names:
        (tmp_path / name).touch()
    with directory(tmp_path) as parent:
        listed = list(win.entries(parent))
        assert len(listed) == len(names)
        assert {name for name, *_ in listed} == names
        name, identity, _ = listed[0]
        file = win.child_fd(parent, name, directory=False, metadata_only=True)
        try:
            entry = os.fstat(file)
            assert stat.S_ISREG(entry.st_mode) and entry.st_ino == identity
        finally:
            os.close(file)


def test_reject_ambiguous_children_and_offline_attributes(tmp_path):
    with directory(tmp_path) as parent:
        for name in ("..", ".", "a/b", "C:sample", "file:stream", "NUL", "bad\\path", "x\0y"):
            with pytest.raises(win.UnsafeEntry):
                win.child_fd(parent, name, directory=False)
    for flags in (0x1000, 0x40000, 0x400000, stat.FILE_ATTRIBUTE_REPARSE_POINT):
        with pytest.raises(win.UnsafeEntry):
            win.check_attributes(flags)


def test_anchored_queries_match_handle_metadata_and_keep_the_read_checks(tmp_path, monkeypatch):
    name = "entry-\U0001f6e1.txt"
    (tmp_path / name).write_bytes(b"example\n")
    with directory(tmp_path) as parent:
        queried = win.file_metadata(parent, name)
        if queried is None:
            pytest.skip("FileStatBasicInformation unavailable on this volume or Windows version")
        opened = fs.metadata(parent, name)
        fs.verify_file(queried, opened)
        assert queried.st_file_attributes == opened.st_file_attributes
        with pytest.raises(fs.Rejected, match="changed_entry"):
            fs.metadata(parent, name, opened.st_ino + 1)

    calls = []
    original = win.child_fd

    def track(parent, component, **kwargs):
        if component == name:
            calls.append(kwargs.get("metadata_only", False))
        return original(parent, component, **kwargs)

    monkeypatch.setattr(win, "child_fd", track)
    fast = scan(tmp_path)
    assert calls == [False]
    calls.clear()
    monkeypatch.setattr(win, "query_by_name", None)
    fallback = scan(tmp_path)
    assert calls == [True, False, True]
    for report in (fast, fallback):
        assert report["coverage"]["bytes_read"] == 8
        del report["coverage"]["duration_ms"]
    assert fast == fallback


@pytest.mark.parametrize("reply", ["unsupported", "short", "device", "wide_id", "directory"])
def test_unusable_query_results_require_a_checked_handle(tmp_path, monkeypatch, reply):
    (tmp_path / "demo").write_bytes(b"ok")
    calls = []

    def query(attrs, io, data, size, kind):
        calls.append(kind)
        io._obj.information = size - (reply == "short")
        info = data._obj
        info.st_dev = info.st_ino = info.file_id[0] = 1
        info.device = 0 if reply == "device" else win.FILE_DEVICE_DISK
        info.file_id[1] = int(reply == "wide_id")
        if reply == "directory":
            info.st_file_attributes = stat.FILE_ATTRIBUTE_DIRECTORY
        return -1 if reply == "unsupported" else 0

    monkeypatch.setattr(win, "query_by_name", query)
    result = scan(tmp_path)
    assert calls == [win.FILE_STAT_BASIC_INFORMATION] * 2
    assert result["status"] == "complete" and result["coverage"]["bytes_read"] == 2


@pytest.mark.parametrize("flags,reason", [
    (stat.FILE_ATTRIBUTE_REPARSE_POINT, "link_or_reparse_point"),
    (0x1000, "offline_file"),
])
def test_query_cannot_authorize_reparse_or_offline_data(tmp_path, monkeypatch, flags, reason):
    (tmp_path / "demo").write_bytes(b"unread")

    def query(attrs, io, data, size, kind):
        io._obj.information = size
        data._obj.st_file_attributes = flags
        return 0

    monkeypatch.setattr(win, "query_by_name", query)
    monkeypatch.setattr(fs, "read_file", lambda *args: pytest.fail("attempted read"))
    result = scan(tmp_path)
    assert result["skipped"] == [{"path": "demo", "reason": reason}]
    assert result["coverage"]["bytes_read"] == 0
