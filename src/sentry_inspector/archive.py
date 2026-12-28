"""Strict GitHub ZIP reader. Member names are virtual and never become disk paths."""
from dataclasses import dataclass
import ntpath
import stat
import struct
import unicodedata
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED
import zlib

from .filesystem import Rejected

# Standard single-volume ZIP only. Bound the index before ZipFile allocates entries.
END = struct.Struct("<4s4H2IH")
LOCAL = struct.Struct("<4s5H3I2H")
MAX_INDEX = 128 * 1024 * 1024
CHUNK = 65536


@dataclass(frozen=True)
class Member:
    path: str
    info: ZipInfo
    offset: int | None


def preflight(stream, limits, check):
    length = stream.seek(0, 2)
    if length > limits.max_download_bytes:
        raise Rejected("download_size_limit")
    start = max(0, length - 65535 - END.size)
    stream.seek(start)
    tail = stream.read()
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or pos + END.size > len(tail):
        raise Rejected("invalid_zip")
    _, disk, first, count, total, size, offset, comment = END.unpack_from(tail, pos)
    if (disk or first or count != total or not count or total == 65535
            or offset + size != start + pos or pos + END.size + comment != len(tail)):
        raise Rejected("invalid_zip")
    if count > limits.max_entries + 1:
        raise Rejected("entry_limit")
    if size > min(MAX_INDEX, limits.max_index_bytes):
        raise Rejected("archive_index_limit")
    if start + pos >= 20:
        stream.seek(start + pos - 20)
        if stream.read(4) == b"PK\x06\x07":
            raise Rejected("unsupported_zip")
    # Count real central records too. The end record alone can understate the count.
    stream.seek(offset)
    for _ in range(count):
        check()
        header = stream.read(46)
        if len(header) != 46 or not header.startswith(b"PK\x01\x02"):
            raise Rejected("invalid_zip")
        name, extra, note, disk = struct.unpack_from("<4H", header, 28)
        if disk or name > 4096 or stream.seek(name + extra + note, 1) > offset + size:
            raise Rejected("invalid_zip")
    if stream.tell() != offset + size:
        raise Rejected("invalid_zip")
    return count, offset


def parts_for(info, limits):
    raw = info.orig_filename
    if raw != info.filename or "\\" in raw or ":" in raw or "\0" in raw or len(raw) > 1024:
        raise Rejected("invalid_archive_path")
    parts = raw.removesuffix("/").split("/")
    if len(parts) - (1 if info.is_dir() else 2) > min(128, limits.max_depth):
        raise Rejected("depth_limit")
    for name in parts:
        if (name in ("", ".", "..") or name.endswith((" ", ".")) or ntpath.isreserved(name)
                or len(name.encode("utf-8")) > 255 or name.casefold() == ".git"):
            raise Rejected("invalid_archive_path")
    if len(parts) == 1 and not info.is_dir():
        raise Rejected("missing_archive_root")
    return parts


def validate_type(info):
    kind = stat.S_IFMT(info.external_attr >> 16)
    expected = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
    if (kind not in (0, expected) or info.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (info.external_attr & 16 and not info.is_dir())):
        raise Rejected("archive_special_file")
    if info.flag_bits & ~0x80e or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
        raise Rejected("unsupported_zip")
    if info.is_dir() and info.file_size:
        raise Rejected("invalid_zip")
    if info.compress_type == ZIP_STORED and info.file_size != info.compress_size:
        raise Rejected("invalid_zip")


def data_offset(stream, archive, info, index_start):
    # ZipFile checks local vs central names, overlapping data and extra fields.
    with archive.open(info):
        pass
    stream.seek(info.header_offset)
    fields = LOCAL.unpack(stream.read(LOCAL.size))
    if fields[2:4] != (info.flag_bits, info.compress_type):
        raise Rejected("invalid_zip")
    if not info.flag_bits & 8 and fields[6:9] != (info.CRC, info.compress_size, info.file_size):
        raise Rejected("invalid_zip")
    offset = stream.tell() + fields[9] + fields[10]
    if offset + info.compress_size > index_start:
        raise Rejected("invalid_zip")
    return offset


def index_archive(stream, limits, check):
    """Validate the entire bounded index, including entries past the analysis cap."""
    count, index_start = preflight(stream, limits, check)
    members, seen, explicit = [], {}, set()
    root = None
    expanded = 0
    try:
        with ZipFile(stream) as archive:
            if len(archive.infolist()) != count:
                raise Rejected("invalid_zip")
            for info in archive.infolist():
                check()
                validate_type(info)
                parts = parts_for(info, limits)
                root = root or parts[0]
                if parts[0] != root:
                    raise Rejected("multiple_archive_roots")
                path = "/".join(parts[1:])
                if path in explicit:
                    raise Rejected("duplicate_archive_path")
                explicit.add(path)
                # Count implicit parents and reject case, Unicode and file/directory aliases.
                for i in range(2, len(parts) + 1):
                    prefix = "/".join(parts[1:i])
                    key = unicodedata.normalize("NFC", prefix.casefold())
                    label = (prefix, i < len(parts) or info.is_dir())
                    if seen.setdefault(key, label) != label:
                        raise Rejected("archive_path_collision")
                    if len(seen) > limits.max_entries:
                        raise Rejected("entry_limit")
                # Even files that will be skipped count against the complete
                # archive expansion budget and undergo all metadata checks.
                expanded += info.file_size
                if expanded > limits.max_extracted_bytes:
                    raise Rejected("extracted_size_limit")
                if info.file_size > limits.max_zip_ratio * max(1, info.compress_size):
                    raise Rejected("compression_ratio_limit")
                offset = data_offset(stream, archive, info, index_start)
                member = Member(path, info, offset if info.file_size <= limits.max_file_bytes else None)
                if info.is_dir():
                    read_member(stream, member, check)
                else:
                    # max_entries bounds this list. The shared scanner enforces
                    # max_files before classifying or decompressing each file.
                    members.append(member)
    except (BadZipFile, UnicodeError, NotImplementedError, RuntimeError, struct.error, OverflowError) as exc:
        raise Rejected("invalid_zip") from exc
    if not members:
        raise Rejected("empty_archive")
    return members, len(seen) - len(members)


def read_member(stream, member, check):
    """Enforce real expansion, including streams that understate their output size."""
    info = member.info
    if member.offset is None:
        raise Rejected("file_size_limit")
    stream.seek(member.offset)
    decoder = zlib.decompressobj(-15) if info.compress_type == ZIP_DEFLATED else None
    remaining = info.compress_size
    data = bytearray()
    while remaining:
        check()
        block = stream.read(min(CHUNK, remaining))
        if not block:
            raise Rejected("invalid_zip")
        remaining -= len(block)
        if decoder is None:
            data.extend(block)
            continue
        while block:
            check()
            try:
                data.extend(decoder.decompress(block, min(CHUNK, info.file_size + 1 - len(data))))
            except zlib.error as exc:
                raise Rejected("invalid_zip") from exc
            if len(data) > info.file_size or decoder.unused_data:
                raise Rejected("invalid_zip")
            block = decoder.unconsumed_tail
    if ((decoder is not None and not decoder.eof) or len(data) != info.file_size
            or zlib.crc32(data) != info.CRC):
        raise Rejected("invalid_zip")
    return bytes(data)
