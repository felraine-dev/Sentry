"""Read-only access to stationary local trees."""
import os
import stat
from pathlib import Path

if os.name == "nt":
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for function in (kernel.GetDriveTypeW, kernel.GetFileAttributesW):
        function.argtypes = [ctypes.c_wchar_p]
        function.restype = ctypes.c_uint


class Rejected(ValueError):
    """Only fixed, non-sensitive reason codes are allowed."""


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def validate_name(name):
    if name in ("", ".", "..") or "/" in name or "\\" in name or ":" in name:
        raise Rejected("invalid_name")
    if os.name == "nt" and (os.path.isreserved(name) or name.endswith((" ", "."))):
        raise Rejected("invalid_name")


def metadata(path):
    # lstat can resolve some Windows reparse tags. Check attributes first.
    if os.name == "nt":
        attributes = kernel.GetFileAttributesW(str(path))
        if attributes == 0xFFFFFFFF:
            raise OSError("metadata unavailable")
        if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Rejected("link_or_reparse_point")
    info = path.lstat()
    if linked(info):
        raise Rejected("link_or_reparse_point")
    return info


def root_path(value):
    path = Path(value)
    if ".." in path.parts or "\0" in str(path):
        raise Rejected("invalid_root")
    if os.name == "nt" and path.anchor and not path.is_absolute():
        raise Rejected("invalid_root")
    # Never resolve() user input. Inspect every component from the drive down.
    path = path.absolute()
    if os.name == "nt":
        if (len(path.drive) != 2 or path.drive[1] != ":"
                or not path.drive[0].isascii() or not path.drive[0].isalpha()):
            raise Rejected("local_drive_required")
        if kernel.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise Rejected("local_drive_required")
    current = Path(path.anchor)
    info = metadata(current)
    for part in path.parts[1:]:
        validate_name(part)
        current /= part
        info = metadata(current)
    if not stat.S_ISDIR(info.st_mode):
        raise Rejected("directory_required")
    return path, info


def verify(info, expected):
    if (linked(info) or not os.path.samestat(info, expected)
            or stat.S_IFMT(info.st_mode) != stat.S_IFMT(expected.st_mode)):
        raise Rejected("changed_entry")


def read_file(path, expected, maximum):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        before = os.fstat(fd)
        verify(before, expected)
        if before.st_nlink != 1 or before.st_size != expected.st_size:
            raise Rejected("changed_entry")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(min(maximum, before.st_size))
        after = os.fstat(fd)
        if len(data) != before.st_size or after.st_size != len(data) or after.st_mtime_ns != before.st_mtime_ns:
            raise Rejected("changed_entry")
        return data
    finally:
        os.close(fd)
