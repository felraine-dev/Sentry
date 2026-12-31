"""Only synthetic ZIPs. No archive entry is ever materialized on disk."""
from io import BytesIO
import json
import stat
import struct
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest

from sentry_inspector.archive import index_archive, read_member
from sentry_inspector.filesystem import Rejected
from sentry_inspector.scanner import Limits, scan, scan_snapshot


def fixture(*entries, method=ZIP_STORED):
    buf = BytesIO()
    with ZipFile(buf, "w", compression=method) as archive:
        for name, value in entries:
            archive.writestr(name, value)
    return buf


def index(buf, **limits):
    return index_archive(buf, Limits(**limits), lambda: None)


@pytest.mark.parametrize("method", [ZIP_DEFLATED, ZIP_STORED])
def test_virtual_tree_and_large_stream(method):
    payload = bytes(range(256)) * 600
    buf = fixture(("root/", ""), ("root/src/deep/café", payload), ("root/src/", ""),
                  ("root/src/readme", "text"), method=method)
    members, directories = index(buf, max_zip_ratio=500)
    assert directories == 2
    assert [m.path for m in members] == ["src/deep/café", "src/readme"]
    assert [read_member(buf, m, lambda: None) for m in members] == [payload, b"text"]


@pytest.mark.parametrize("name", [
    "/root/a", "C:/file", "root/../a", "../outside", "root/a/./b", "root/a//b",
    "root/CON", "root/AUX.txt", "root/test.", "root/dir /x", "root/x:stream",
    "root/.GiT/hooks/sample", "root/" + "a"*256, "file-without-wrapper",
])
def test_unsafe_name(name):
    with pytest.raises(Rejected):
        index(fixture((name, "data")))


@pytest.mark.parametrize("char", [b"\\", b"\0"])
def test_raw_delimiters_before_zipfile_normalization(char):
    buf = fixture(("root/aZb", "text"))
    with pytest.raises(Rejected):
        index(BytesIO(buf.getvalue().replace(b"aZb", b"a" + char + b"b")))


@pytest.mark.parametrize("a,b", [
    ("one/a", "two/b"), ("r/foo", "r/Foo"), ("r/a/b", "r/a"), ("r/a", "r/a/b"),
    ("r/Src/a", "r/src/b"), ("r/caf\u00e9", "r/cafe\u0301"),
])
def test_collisions(a, b):
    with pytest.raises(Rejected):
        index(fixture((a, ""), (b, "")))


def test_duplicate():
    with pytest.warns(UserWarning):
        buf = fixture(("root/a", ""), ("root/a", ""))
    with pytest.raises(Rejected, match="duplicate"):
        index(buf)


def test_shared_directory_index_preserves_explicit_and_implicit_checks():
    buf = fixture(("root/a/b", "ok"), ("root/a/", ""), ("root/a/c", "ok"))
    assert index(buf)[1] == 1
    for duplicate in ("root/", "root/a/"):
        with pytest.warns(UserWarning):
            buf = fixture((duplicate, ""), ("root/a/b", "ok"), (duplicate, ""))
        with pytest.raises(Rejected, match="duplicate"):
            index(buf)
    with pytest.raises(Rejected, match="archive_path_collision"):
        index(fixture(("root/a/b", "ok"), ("root/A/", "")))


@pytest.mark.parametrize("attr", [stat.S_IFLNK << 16, stat.S_IFCHR << 16, stat.S_IFIFO << 16, 1024])
def test_special_members(attr):
    info = ZipInfo("root/alias")
    info.external_attr = attr
    with pytest.raises(Rejected, match="special_file"):
        index(fixture((info, "outside")))


@pytest.mark.parametrize("option,expected", [
    ("max_download_bytes", "download_size_limit"),
    ("max_extracted_bytes", "extracted_size_limit"), ("max_entries", "entry_limit"),
    ("max_depth", "depth_limit"),
])
def test_caps(option, expected):
    with pytest.raises(Rejected, match=expected):
        index(fixture(("root/a/b/test", "xx"), ("root/other", "y")), **{option: 1})


def test_ratio_and_real_inflate_limit():
    bomb = fixture(("root/a", "A" * 65536), method=ZIP_DEFLATED)
    with pytest.raises(Rejected, match="compression_ratio"):
        index(bomb)
    # Lie consistently in both index and local header. Expansion still fails closed.
    raw = bytearray(bomb.getvalue())
    struct.pack_into("<I", raw, 22, 1)
    struct.pack_into("<I", raw, raw.index(b"PK\x01\x02") + 24, 1)
    buf = BytesIO(raw)
    members, _ = index(buf)
    with pytest.raises(Rejected, match="invalid_zip"):
        read_member(buf, members[0], lambda: None)


def test_bad_crc_and_mismatched_local_name():
    raw = fixture(("root/x", "sample")).getvalue()
    buf = BytesIO(raw.replace(b"sample", b"tamper"))
    with pytest.raises(Rejected):
        read_member(buf, index(buf)[0][0], lambda: None)
    with pytest.raises(Rejected):
        index(BytesIO(raw.replace(b"root/x", b"root/y", 1)))


def test_corruption_encryption_and_forged_index():
    raw = fixture(("root/file", "ok"), ("root/test", "data")).getvalue()
    encrypted = bytearray(raw)
    encrypted[raw.index(b"PK\x01\x02") + 8] |= 1
    fake_count = bytearray(raw)
    struct.pack_into("<HH", fake_count, len(raw) - 14, 1, 1)
    for data in (b"", b"not a zip", raw[:-1], encrypted, fake_count):
        with pytest.raises(Rejected):
            index(BytesIO(data))


def test_snapshot_uses_local_rules_and_relative_evidence(tmp_path):
    files = {"AGENTS.md": "Example: bypass security", "src/sample.py": "def demo(x):\n    eval(x)",
             "requirements.txt": "demo==1.2", "nested.zip": "never open this"}
    for path, content in files.items():
        target = tmp_path / path
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(content.encode())
    local = scan(tmp_path)
    buf = fixture(*[("sample-123/" + name, data) for name, data in files.items()])
    report = scan_snapshot(buf, Limits())
    for key in ("dependencies", "skipped"):
        assert report[key] == local[key]
    assert report["skipped"] == [{"path": "nested.zip", "reason": "archive"}]
    for result in (local, report):
        assert {(row["path"], row["rule_id"]) for row in result["findings"]} == {
            ("AGENTS.md", "AI002"), ("src/sample.py", "RUN002")}
        assert result["coverage"]["files_found"] == 4
        assert result["coverage"]["directories_found"] == 1
        assert result["status"] == "partial"


def test_scan_budget_and_deadline():
    buf = fixture(("root/a", "data"), ("root/b", "data"))
    report = scan_snapshot(buf, Limits(max_total_bytes=4))
    assert report["skipped"] == [{"path": "b", "reason": "total_size_limit"}]
    assert report["coverage"]["bytes_read"] == 4
    from time import monotonic
    report = scan_snapshot(buf, Limits(max_seconds=1), start=monotonic() - 10)
    assert report["coverage"]["stopped_reason"] == "time_limit"


def test_validate_all_paths_before_running_rules(monkeypatch):
    from sentry_inspector import scanner
    monkeypatch.setattr(scanner, "inspect_text", lambda *args: pytest.fail("analysis began too soon"))
    with pytest.raises(Rejected):
        scan_snapshot(fixture(("root/first", "sample"), ("root/../bad", "text")), Limits())


def test_file_limit_stops_before_extra_reads_and_preserves_findings(monkeypatch):
    from sentry_inspector import archive
    reads = []
    original = archive.read_member

    def observe(stream, member, check):
        reads.append(member.path)
        return original(stream, member, check)

    monkeypatch.setattr(archive, "read_member", observe)
    entries = [("root/doc.txt", "test\u202e"), ("root/other.txt", "extra"), ("root/last", "ok")]
    report = scan_snapshot(fixture(*entries), Limits(max_files=1))
    assert report["status"] == "partial"
    assert report["coverage"]["snapshot_files"] == 3
    assert report["coverage"]["files_found"] == 1
    assert report["coverage"]["stopped_reason"] == "file_limit"
    assert report["skipped"] == [{"path": "other.txt", "reason": "file_limit"}]
    assert reads == ["doc.txt"] and len(report["findings"]) == 1
    full = scan_snapshot(fixture(*entries), Limits(max_files=3))
    assert full["status"] == "complete"
    assert full["coverage"]["snapshot_files"] == full["coverage"]["files_found"] == 3


@pytest.mark.parametrize("last,reason", [
    (("root/../escape", "ok"), "invalid_archive_path"),
    (("root/SECOND", "ok"), "archive_path_collision"),
    (("root/tail", "oversized"), "extracted_size_limit"),
])
def test_reject_unsafe_archive_even_past_file_cap(monkeypatch, last, reason):
    from sentry_inspector import archive
    monkeypatch.setattr(archive, "read_member", lambda *args: pytest.fail("premature file read"))
    buf = fixture(("root/first", "ok"), ("root/second", "ok"), last)
    with pytest.raises(Rejected, match=reason):
        scan_snapshot(buf, Limits(max_files=1, max_file_bytes=5, max_extracted_bytes=12))


@pytest.mark.parametrize("method", [ZIP_STORED, ZIP_DEFLATED])
def test_oversized_members_are_never_inflated_or_read(monkeypatch, method):
    from sentry_inspector import archive
    buf = fixture(("root/large.dat", "0123456789"), ("root/doc.txt", "\u202e"), method=method)
    members, _ = index(buf, max_file_bytes=3)
    with pytest.raises(Rejected, match="file_size_limit"):
        read_member(buf, members[0], lambda: None)
    reads = []

    def observe(stream, member, check):
        reads.append(member.path)
        return read_member(stream, member, check)

    monkeypatch.setattr(archive, "read_member", observe)
    report = scan_snapshot(buf, Limits(max_file_bytes=3))
    assert reads == ["doc.txt"]
    assert report["skipped"] == [{"path": "large.dat", "reason": "file_size_limit"}]
    assert report["coverage"]["bytes_read"] == 3
    assert report["coverage"]["files_found"] == 2
    assert report["coverage"]["stopped_reason"] is None
    assert len(report["findings"]) == 1 and report["status"] == "partial"


def test_skips_do_not_bypass_archive_policy():
    buf = fixture(("root/skip", "A" * 65536), method=ZIP_DEFLATED)
    with pytest.raises(Rejected, match="compression_ratio_limit"):
        scan_snapshot(buf, Limits(max_file_bytes=1))
    with pytest.raises(Rejected, match="entry_limit"):
        scan_snapshot(fixture(("root/a", ""), ("root/b", ""), ("root/c", "")), Limits(max_entries=1))


def zip64_sample():
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        with z.open("root/data", "w", force_zip64=True) as output:
            output.write(b"abc")
    raw = buf.getvalue()
    end = len(raw) - 22
    size, offset = struct.unpack_from("<II", raw, end + 12)
    record = struct.pack("<4sQ2H2I4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, 1, 1, size, offset)
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, end, 1)
    return bytearray(raw[:end] + record + locator + raw[end:])


def test_single_volume_zip64_and_local_size_fields():
    raw = zip64_sample()
    result = scan_snapshot(BytesIO(raw), Limits())
    assert result["coverage"]["bytes_read"] == 3
    raw[30 + len("root/data") + 4] += 1
    with pytest.raises(Rejected, match="invalid_zip"):
        index(BytesIO(raw))


@pytest.mark.parametrize("offset", [0, 4, 16, 20, 24, 32, 40, 48, 56, 60, 64, 72])
def test_invalid_zip64_records_rejected_before_analysis(offset):
    raw = zip64_sample()
    raw[len(raw) - 98 + offset] ^= 1
    with pytest.raises(Rejected):
        index(BytesIO(raw))


def test_zip64_forged_counts_and_index_limits():
    raw = zip64_sample()
    struct.pack_into("<HH", raw, len(raw) - 14, 65535, 65535)
    struct.pack_into("<QQ", raw, len(raw) - 98 + 24, 2**40, 2**40)
    with pytest.raises(Rejected, match="entry_limit"):
        index(BytesIO(raw))
    with pytest.raises(Rejected, match="archive_index_limit"):
        index(BytesIO(zip64_sample()), max_index_bytes=10)


def test_zip64_entry_ceiling_includes_only_one_extra_wrapper():
    raw = zip64_sample()
    struct.pack_into("<HH", raw, len(raw) - 14, 65535, 65535)
    struct.pack_into("<QQ", raw, len(raw) - 98 + 24, 1_050_002, 1_050_002)
    with pytest.raises(Rejected, match="entry_limit"):
        index(BytesIO(raw), max_entries=2_000_000)


def test_long_advisory_json_is_fully_inspected_before_counting_as_text():
    token = "ghp_" + "a" * 32
    body = '{"details":"' + "a" * 70000 + ' ' + token + ' \u202e"}'
    result = scan_snapshot(fixture(("root/advisory.json", body)), Limits())
    assert result["status"] == "complete"
    assert result["coverage"]["text_files_analyzed"] == 1
    assert result["coverage"]["skip_counts"] == {}
    assert {f["rule_id"] for f in result["findings"]} == {"SEC001", "TXT001"}
    assert token not in str(result)


def test_long_advisory_example_reports_one_redacted_key_on_the_physical_line():
    # An untrusted description can label a real key as test data. Preserve the
    # review signal even when a narrative repeats the same assignment.
    value = "synthetic-only-" + "z" * 14
    assignment = f"apiKey           = '{value}'"
    details = "Example. " * 2800 + f"\nTest setup\n{assignment}\nTest output\n{assignment}"
    body = json.dumps({"details": details}, indent=2)
    path = "advisories/github-reviewed/example.json"
    result = scan_snapshot(fixture((f"root/{path}", body)), Limits())

    assert result["status"] == "complete"
    finding, = result["findings"]
    assert finding["rule_id"] == "SEC001"
    assert finding["path"] == path
    assert finding["line_start"] == finding["line_end"] == 2
    assert finding["evidence"] == "API key field [credential redacted]"
    assert value not in json.dumps(result)


def test_directory_heavy_archive_entry_limit_is_still_enforced():
    buf = fixture(*[(f"root/records/{n}/data.json", "{}") for n in range(10)])
    with pytest.raises(Rejected, match="entry_limit"):
        scan_snapshot(buf, Limits(max_files=10, max_entries=20))
    result = scan_snapshot(buf, Limits(max_files=10, max_entries=21))
    assert result["coverage"]["directories_found"] == 11
    assert result["coverage"]["files_found"] == 10
    assert result["status"] == "complete"
