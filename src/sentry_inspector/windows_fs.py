"""Read-only Windows primitives. Child operations take a parent fd and one component."""
import ctypes as c
from ctypes import wintypes as w
import msvcrt
import os
import stat
import sys

# https://learn.microsoft.com/windows/win32/api/winternl/nf-winternl-ntcreatefile
# https://learn.microsoft.com/windows/win32/api/winbase/ns-winbase-file_id_both_dir_info
kernel = c.WinDLL("kernel32", use_last_error=True)
ntdll = c.WinDLL("ntdll")
READ_ATTRIBUTES = 0x80
SYNCHRONIZE = 0x100000
READ_DATA_OR_LIST_DIRECTORY = 1
SHARE_ALL = 7
SHARE_READ = 1
OPEN_EXISTING = 3  # Win32 creation disposition
BACKUP_SEMANTICS = 0x02000000
OPEN_REPARSE_POINT = 0x00200000
OBJ_CASE_INSENSITIVE = 0x40
OBJ_DONT_REPARSE = 0x1000
FILE_OPEN = 1  # NT creation disposition, never create or replace
FILE_DIRECTORY_FILE = 1
FILE_NON_DIRECTORY_FILE = 0x40
FILE_SYNCHRONOUS_IO_NONALERT = 0x20
FILE_ATTRIBUTE_TAG_INFO = 9
FILE_ID_BOTH_DIR_INFO = 10
FILE_STAT_BASIC_INFORMATION = 77
FILE_DEVICE_DISK = 7
ERROR_NO_MORE_FILES = 18
REMOTE_DATA = 0x1000 | 0x40000 | 0x400000  # offline, recall on open/data access


class UnicodeString(c.Structure):
    _fields_ = [("length", w.USHORT), ("capacity", w.USHORT), ("data", w.LPWSTR)]


class ObjectAttributes(c.Structure):
    _fields_ = [("length", w.ULONG), ("parent", w.HANDLE),
                ("name", c.POINTER(UnicodeString)), ("flags", w.ULONG),
                ("security", c.c_void_p), ("quality", c.c_void_p)]


class IoStatus(c.Structure):
    _fields_ = [("status", c.c_void_p), ("information", c.c_size_t)]


class DirectoryEntry(c.Structure):
    _fields_ = [("next", w.DWORD), ("index", w.DWORD), ("times", c.c_int64 * 4),
                ("size", c.c_int64), ("allocated", c.c_int64), ("attributes", w.DWORD),
                ("length", w.DWORD), ("ea_size", w.DWORD), ("short_length", c.c_byte),
                ("short_name", w.WCHAR * 12), ("identity", c.c_uint64)]


# https://learn.microsoft.com/windows-hardware/drivers/ddi/ntifs/ns-ntifs-file_stat_basic_information
class FileStatBasic(c.Structure):
    """Only used for ordinary disk files with a verified 64-bit identity."""
    _fields_ = [
        ("st_ino", c.c_uint64), ("creation", c.c_int64), ("access", c.c_int64),
        ("write", c.c_int64), ("change", c.c_int64), ("allocated", c.c_int64),
        ("st_size", c.c_int64), ("st_file_attributes", w.DWORD), ("tag", w.DWORD),
        ("st_nlink", w.DWORD), ("device", w.DWORD), ("characteristics", w.DWORD),
        ("reserved", w.DWORD), ("st_dev", c.c_uint64), ("file_id", c.c_uint64 * 2),
    ]
    st_mode = stat.S_IFREG

    @property
    def st_mtime_ns(self):
        # FILETIME uses 100 ns ticks since 1601. Compare in os.fstat units.
        return (self.write - 116444736000000000) * 100


def bind(fn, result, *args):
    fn.restype, fn.argtypes = result, args
    return fn


drive_type = bind(kernel.GetDriveTypeW, w.UINT, w.LPCWSTR)
create = bind(kernel.CreateFileW, w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
              c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
info = bind(kernel.GetFileInformationByHandleEx, w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
close = bind(kernel.CloseHandle, w.BOOL, w.HANDLE)
nt_open = bind(ntdll.NtCreateFile, w.LONG, c.POINTER(w.HANDLE), w.DWORD,
               c.POINTER(ObjectAttributes), c.POINTER(IoStatus), c.c_void_p,
               w.DWORD, w.DWORD, w.DWORD, w.DWORD, c.c_void_p, w.DWORD)
dos_error = bind(ntdll.RtlNtStatusToDosError, w.ULONG, w.LONG)
query_by_name = None
if sys.getwindowsversion().build >= 26048 and hasattr(ntdll, "NtQueryInformationByName"):
    query_by_name = bind(ntdll.NtQueryInformationByName, w.LONG, c.POINTER(ObjectAttributes),
                         c.POINTER(IoStatus), c.c_void_p, w.ULONG, c.c_int)


class UnsafeEntry(OSError):
    """A fixed reason suitable for a skip record."""


def check_attributes(attrs):
    if attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise UnsafeEntry("link_or_reparse_point")
    if attrs & REMOTE_DATA:
        raise UnsafeEntry("offline_file")


def as_fd(handle):
    try:
        attributes = (w.DWORD * 2)()
        if not info(handle, FILE_ATTRIBUTE_TAG_INFO, attributes, c.sizeof(attributes)):
            raise c.WinError(c.get_last_error())
        check_attributes(attributes[0])
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        close(handle)
        raise


def drive_fd(anchor):
    if drive_type(anchor) not in (2, 3, 6):
        raise UnsafeEntry("local_drive_required")
    handle = create(anchor, READ_ATTRIBUTES | READ_DATA_OR_LIST_DIRECTORY, SHARE_ALL, None,
                    OPEN_EXISTING, BACKUP_SEMANTICS | OPEN_REPARSE_POINT, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    return as_fd(handle)


def child_attributes(parent, name):
    """Use the same single-component, no-reparse lookup for queries and opens."""
    if (not name or name.endswith((" ", ".")) or os.path.isreserved(name)
            or any(x in name for x in "/\\:\0")):
        raise UnsafeEntry("invalid_name")
    length = len(name.encode("utf-16-le", "surrogatepass"))
    if length > 510:
        raise UnsafeEntry("invalid_name")
    string = UnicodeString(length, length + 2, name)
    return ObjectAttributes(c.sizeof(ObjectAttributes), msvcrt.get_osfhandle(parent),
                            c.pointer(string), OBJ_CASE_INSENSITIVE | OBJ_DONT_REPARSE, None, None)


def file_metadata(parent, name):
    """Query the anchored name without another handle. None requires a full checked open."""
    if query_by_name is None:
        return None
    attrs = child_attributes(parent, name)
    result = FileStatBasic()
    io = IoStatus()
    status = query_by_name(c.byref(attrs), c.byref(io), c.byref(result),
                           c.sizeof(result), FILE_STAT_BASIC_INFORMATION)
    if status & 0xffffffff == 0xc000050b:  # STATUS_REPARSE_POINT_ENCOUNTERED
        raise UnsafeEntry("link_or_reparse_point")
    if status != 0 or io.information != c.sizeof(result):
        return None
    check_attributes(result.st_file_attributes)
    if result.tag:
        raise UnsafeEntry("link_or_reparse_point")
    if (result.device != FILE_DEVICE_DISK or not result.st_dev or not result.st_ino
            or result.st_file_attributes & (stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_DEVICE)
            or result.st_size < 0 or result.file_id[1] or result.file_id[0] != result.st_ino):
        return None
    return result


def child_fd(parent, name, *, directory, metadata_only=False):
    """Open exactly one prevalidated component, relative to a live directory handle."""
    attrs = child_attributes(parent, name)
    handle = w.HANDLE()
    io = IoStatus()
    access = READ_ATTRIBUTES | SYNCHRONIZE
    options = OPEN_REPARSE_POINT | FILE_SYNCHRONOUS_IO_NONALERT
    if not metadata_only:
        access |= READ_DATA_OR_LIST_DIRECTORY
        options |= FILE_DIRECTORY_FILE if directory else FILE_NON_DIRECTORY_FILE
    share = SHARE_ALL if directory or metadata_only else SHARE_READ
    status = nt_open(c.byref(handle), access, c.byref(attrs), c.byref(io), None,
                     0, share, FILE_OPEN, options, None, 0)
    if status < 0:
        if status & 0xffffffff == 0xc000050b:  # STATUS_REPARSE_POINT_ENCOUNTERED
            raise UnsafeEntry("link_or_reparse_point")
        raise c.WinError(dos_error(status))
    return as_fd(handle.value)


def entries(fd):
    """Enumerate the open directory without resolving its path again."""
    handle = msvcrt.get_osfhandle(fd)
    buffer = c.create_string_buffer(65536)
    header = c.sizeof(DirectoryEntry)
    while True:
        if not info(handle, FILE_ID_BOTH_DIR_INFO, buffer, len(buffer)):
            error = c.get_last_error()
            if error == ERROR_NO_MORE_FILES:
                return
            raise c.WinError(error)
        offset = 0
        while True:
            if offset + header > len(buffer):
                raise OSError("invalid directory buffer")
            entry = DirectoryEntry.from_buffer(buffer, offset)
            size = entry.next or len(buffer) - offset
            if (entry.length % 2 or entry.length + header > size or offset + size > len(buffer)
                    or entry.next % 8):
                raise OSError("invalid directory record")
            start = offset + header
            name = buffer[start:start + entry.length].decode("utf-16-le", "surrogatepass")
            if name not in (".", ".."):
                yield name, entry.identity, entry.attributes
            if not entry.next:
                break
            offset += entry.next
