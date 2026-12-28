"""NTFS integration tests use only disposable directories."""
import os
import stat
from contextlib import contextmanager

import pytest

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
