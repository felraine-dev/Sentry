"""Read-only, descriptor-relative traversal. Do not reopen scanned paths by name."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat

if os.name == "nt":
    from . import windows_fs as win


class Rejected(ValueError):
    """Only fixed, non-sensitive reason codes are allowed."""


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def validate_name(name):
    if (name in ("", ".", "..") or "/" in name or "\\" in name or ":" in name
            or "\0" in name):
        raise Rejected("invalid_name")
    if os.name == "nt" and (os.path.isreserved(name) or name.endswith((" ", "."))):
        raise Rejected("invalid_name")


def checked(info):
    if linked(info):
        raise Rejected("link_or_reparse_point")
    return info


def child_fd(parent, name, directory):
    validate_name(name)
    if os.name == "nt":
        try:
            return win.child_fd(parent, name, directory=directory)
        except win.UnsafeEntry as exc:
            raise Rejected(str(exc)) from None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if directory:
        flags |= os.O_DIRECTORY
    return os.open(name, flags, dir_fd=parent)


def metadata(parent, name, identity=None, attributes=0):
    if os.name == "nt":
        try:
            win.check_attributes(attributes)
            # Only enumerated files qualify. Root components and directories
            # keep their existing handle-based metadata checks.
            info = None
            if identity is not None and not attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
                info = win.file_metadata(parent, name)
            if info is None:
                fd = win.child_fd(parent, name, directory=False, metadata_only=True)
                try:
                    info = os.fstat(fd)
                finally:
                    os.close(fd)
        except win.UnsafeEntry as exc:
            raise Rejected(str(exc)) from None
    else:
        validate_name(name)
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    checked(info)
    if identity is not None and identity != info.st_ino:
        raise Rejected("changed_entry")
    return info


def entries(fd):
    if os.name == "nt":
        yield from win.entries(fd)
    else:
        with os.scandir(fd) as stream:
            for entry in stream:
                yield entry.name, entry.inode(), 0


def verify(info, expected):
    if (linked(info) or not os.path.samestat(info, expected)
            or stat.S_IFMT(info.st_mode) != stat.S_IFMT(expected.st_mode)):
        raise Rejected("changed_entry")


@contextmanager
def directory(parent, components, expected=None):
    """Anchor every step to a directory fd, retaining at most two extra handles."""
    current = parent
    try:
        for name in components:
            if expected is None:
                # Reject a linked root explicitly, even where O_NOFOLLOW raises
                # the same error for a link as for a missing directory.
                prior = metadata(current, name)
            child = child_fd(current, name, True)
            if current != parent:
                os.close(current)
            current = child
            if expected is None:
                verify(os.fstat(current), prior)
            elif os.fstat(current).st_dev != expected.st_dev:
                raise Rejected("different_device")
        info = checked(os.fstat(current))
        if not stat.S_ISDIR(info.st_mode):
            raise Rejected("directory_required")
        if expected is not None:
            verify(info, expected)
        yield current, info
    finally:
        if current != parent:
            os.close(current)


@contextmanager
def open_root(value):
    if not os.fspath(value):
        raise Rejected("invalid_root")
    path = Path(value)
    if ".." in path.parts or "\0" in str(path):
        raise Rejected("invalid_root")
    if os.name == "nt" and path.anchor and not path.is_absolute():
        raise Rejected("invalid_root")
    path = path.absolute()
    if os.name == "nt":
        if (len(path.drive) != 2 or path.drive[1] != ":"
                or not path.drive[0].isascii() or not path.drive[0].isalpha()):
            raise Rejected("local_drive_required")
        try:
            anchor = win.drive_fd(path.anchor)
        except win.UnsafeEntry as exc:
            raise Rejected(str(exc)) from None
    else:
        if not hasattr(os, "O_NOFOLLOW") or os.scandir not in os.supports_fd:
            raise Rejected("unsupported_filesystem")
        anchor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with directory(anchor, path.parts[1:]) as opened:
            yield opened
    finally:
        os.close(anchor)


def verify_file(info, expected):
    verify(info, expected)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_size != expected.st_size or info.st_mtime_ns != expected.st_mtime_ns):
        raise Rejected("changed_entry")


def read_file(parent, name, expected, maximum, account):
    """Check type, identity and revision before and after bounded reads."""
    if not 0 <= expected.st_size <= maximum:
        raise Rejected("file_size_limit")
    fd = child_fd(parent, name, False)
    try:
        verify_file(os.fstat(fd), expected)
        remaining = expected.st_size
        chunks = []
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                raise Rejected("changed_entry")
            account(len(chunk))
            chunks.append(chunk)
            remaining -= len(chunk)
        verify_file(os.fstat(fd), expected)
        verify_file(metadata(parent, name, expected.st_ino), expected)
        return b"".join(chunks)
    finally:
        os.close(fd)
