"""Strict GitHub ZIP reader. Member names are virtual and never become disk paths."""
from dataclasses import dataclass
import ntpath
import stat
import struct
import unicodedata
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED
import zlib

from .filesystem import Rejected

# Bound the single-volume index before ZipFile allocates entries.
END = struct.Struct("<4s4H2IH")
LOCATOR = struct.Struct("<4sIQI")
END64 = struct.Struct("<4sQ2H2I4Q")
LOCAL = struct.Struct("<4s5H3I2H")
MAX_INDEX = 160 * 1024 * 1024
MAX_ENTRIES = 1_050_000
CHUNK = 65536


@dataclass(frozen=True, slots=True)
class Member:
    path: str
    info: ZipInfo
    offset: int | None


def index_bounds(stream, end, count, size, offset):
    """Accept only a contiguous fixed-size ZIP64 end record and locator."""
    if end >= LOCATOR.size:
        stream.seek(end - LOCATOR.size)
        sig, disk, at, disks = LOCATOR.unpack(stream.read(LOCATOR.size))
        if sig == b"PK\x06\x07":
            if disk or disks != 1 or at + END64.size + LOCATOR.size != end:
                raise Rejected("invalid_zip")
            stream.seek(at)
            sig, length, _, _, disk, first, here, total, length64, start64 = END64.unpack(
                stream.read(END64.size))
            if (sig != b"PK\x06\x06" or length != 44 or disk or first or here != total
                    or count not in (total, 0xffff) or size not in (length64, 0xffffffff)
                    or offset not in (start64, 0xffffffff) or start64 + length64 != at):
                raise Rejected("invalid_zip")
            return total, length64, start64
    if offset + size != end:
        raise Rejected("invalid_zip")
    return count, size, offset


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
    if disk or first or count != total or pos + END.size + comment != len(tail):
        raise Rejected("invalid_zip")
    count, size, offset = index_bounds(stream, start + pos, count, size, offset)
    if not count:
        raise Rejected("invalid_zip")
    if count > min(MAX_ENTRIES, limits.max_entries) + 1:
        raise Rejected("entry_limit")
    if size > min(MAX_INDEX, limits.max_index_bytes):
        raise Rejected("archive_index_limit")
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


def local_sizes(stream, fields):
    compressed, size = fields[7:9]
    if 0xffffffff not in (size, compressed):
        return compressed, size
    stream.seek(fields[9], 1)
    extra = stream.read(fields[10])
    pos = 0
    sizes = None
    while pos < len(extra):
        tag, length = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if pos + length > len(extra):
            raise Rejected("invalid_zip")
        if tag == 1:
            if sizes is not None or length != 8 * (size, compressed).count(0xffffffff):
                raise Rejected("invalid_zip")
            sizes = iter(struct.unpack_from("<" + "Q" * (length // 8), extra, pos))
        pos += length
    if sizes is None:
        raise Rejected("invalid_zip")
    size = next(sizes) if size == 0xffffffff else size
    compressed = next(sizes) if compressed == 0xffffffff else compressed
    return compressed, size


def data_offset(stream, archive, info, index_start):
    # ZipFile checks local vs central names, overlapping data and extra fields.
    with archive.open(info):
        pass
    stream.seek(info.header_offset)
    fields = LOCAL.unpack(stream.read(LOCAL.size))
    if fields[2:4] != (info.flag_bits, info.compress_type):
        raise Rejected("invalid_zip")
    offset = stream.tell() + fields[9] + fields[10]
    if not info.flag_bits & 8 and (
            fields[6] != info.CRC or local_sizes(stream, fields) != (info.compress_size, info.file_size)):
        raise Rejected("invalid_zip")
    if offset + info.compress_size > index_start:
        raise Rejected("invalid_zip")
    return offset


def index_archive(stream, limits, check, progress=None):
    """Validate the entire bounded index, including entries past the analysis cap."""
    count, index_start = preflight(stream, limits, check)
    members, seen = [], {}
    wrapper_seen = False
    root = None
    expanded = 0
    try:
        with ZipFile(stream) as archive:
            if len(archive.infolist()) != count:
                raise Rejected("invalid_zip")
            for number, info in enumerate(archive.infolist(), 1):
                check()
                if progress and number % 5000 == 0:
                    progress("indexing", number)
                validate_type(info)
                parts = parts_for(info, limits)
                root = root or parts[0]
                if parts[0] != root:
                    raise Rejected("multiple_archive_roots")
                path = "/".join(parts[1:])
                if not path:
                    if wrapper_seen:
                        raise Rejected("duplicate_archive_path")
                    wrapper_seen = True
                # Count implicit parents and reject case, Unicode and file/directory aliases.
                for i in range(2, len(parts) + 1):
                    explicit = i == len(parts)
                    prefix = path if explicit else "/".join(parts[1:i])
                    key = unicodedata.normalize("NFC", prefix.casefold())
                    directory = not explicit or info.is_dir()
                    prior = seen.get(key)
                    if prior is not None:
                        if prior[0] != prefix or prior[1] != directory:
                            raise Rejected("archive_path_collision")
                        if not explicit:
                            continue
                        if prior[2]:
                            raise Rejected("duplicate_archive_path")
                    # Share ordinary lowercase paths and track explicit directories
                    # in the same index as implicit parents.
                    seen[prefix if key == prefix else key] = (prefix, directory, explicit)
                    if len(seen) > min(MAX_ENTRIES, limits.max_entries):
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
